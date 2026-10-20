#Importing Libraries
#Standard Libraries
import math
import sys
from typing import Dict, Any
#Third Party Libraries
from gurobipy import Model, GRB
import pandas as pd
import numpy as np
from filtering_trains import Filtering
import traceback
from ortools.sat.python import cp_model

#Local Application Imports
from data_preprocessing import Data_Preparation  #Class for data preprocessing

#Trains whose times are fixed from an earlier pass (set by scheduling()); they are skipped by the
#origin-time window below, since their fixed values may legitimately sit outside it (they were
#allowed to drift when pinned from a neighbouring segment). Empty by default = no behaviour change.
FIXED_TRAINS = set()

#train number -> value of the 25 km allowance counter at the start of this model's piece of the route
#(set by scheduling()). Empty by default = every train's counter starts at 0, the original behaviour.
DISTANCE_OFFSET = {}

class DataLoader:
    def __init__(self, 
                 filtered_train_schedule_file_path: str,
                 station_lines_file_path: str,
                 connections_file_path: str,
                 block_section_file_path: str,
                 train_master_file_path: str,
                 block_section_lines:str,
                 list_of_trains:list):
        #print("Check_1") #Check1
        self.data_prep = Data_Preparation(list_of_trains,filtered_train_schedule_file_path,
                                          station_lines_file_path,
                                          connections_file_path,
                                          block_section_file_path,
                                          train_master_file_path,
                                          block_section_lines)
        #print("Check_2") #Check1
        self.data = self._build_data_dict()
    
    def _build_data_dict(self) -> Dict[str, Any]:
        return {
            "trains": self.data_prep.list_of_trains,
            "train_stations_route": self.data_prep.route,
            "train_blocks_route": self.data_prep.block_route,
            "train_block_traveltime": self.data_prep.travel_time,
            "train_station_halttime": self.data_prep.stopping_time,
            "train_starting_time": self.data_prep.starting_time,
            "station_lines_count": self.data_prep.platform_count,
            "block_lines_count": self.data_prep.block_lines,
            "station_block_valid_connection": self.data_prep.valid,
            "super_blocks": self.data_prep.super_blocks_dict,
            "train_platforms_route": self.data_prep.platform_route,
            "station_platform_lines": self.data_prep.station_platform_lines,
            "block_route_pairs": self.data_prep.block_route_pairs,
            "cumulative_distance": self.data_prep.cum_distance,
            "train_blocks_route_sorted": self.data_prep.block_route_sorted,
            "train_block_max_speed": self.data_prep.max_speed,
            "train_block_min_travel_time": self.data_prep.min_travel_time,
            "block_length": self.data_prep.block_length,
            "train_priority": self.data_prep.train_priority, 
            "traffic_allowance": self.data_prep.traffic_allowance,
            "engg_allowance": self.data_prep.engg_allowance,
            "constraint_allowance": self.data_prep.constraint_allowance,
            "train_station_halttime_new": self.data_prep.stopping_time_new,
            "valid_lines":self.data_prep.valid_lines,
            "day_movement": self.data_prep.day_movement


            #"train_block_min_travel_time":self.data_prep.travel_time
        }
    
    def modify_data_mip(self):
        """
        Modify data dictionary to prepare for MIP model:
        1. Build binary list indicating which station lines have platforms.
        2. Create dictionary containing valid station-block connections.
        """

        # 1. Binary list for station-platform lines
        for key in self.data['station_platform_lines']:
            plat_lines = self.data['station_platform_lines'][key]
            lis = []
            for line in range(self.data['station_lines_count'][key]):
                lis.append(1 if (line + 1) in plat_lines else 0)
            self.data['station_platform_lines'][key] = lis

        # 2. Valid connections between station and block nodes
        self.data['valid_connection'] = {}
        for station, block_dict in self.data['station_block_valid_connection'].items():
            for block, val in block_dict.items():
                if station == block.split('-')[0]:
                    self.data['valid_connection'][(station, block)] = val
                else:
                    self.data['valid_connection'][(block, station)] = val
                


def _normalize_train_id(train):
    """Accepts either a (train_num, day) tuple or a 'train_day' string (the
    format scheduling()'s retry/batching logic sometimes produces) and always
    returns a (int, int) tuple. Defends MIP_Heuristic against the string/tuple
    format inconsistencies found in scheduling()'s infeasibility-retry path --
    rather than relying on every caller to pass the right format, normalize
    once here so the rest of this class can assume tuples throughout."""
    if isinstance(train, str) and '_' in train:
        num_str, day_str = train.rsplit('_', 1)
        return (int(num_str), int(day_str))
    return train


class MIP_Heuristic:

    def __init__(self,all_trains, blocked_trains, blocked_variables,current_batch_trains,
                 blocked_trains_timetable,
                 filtered_train_schedule_file_path: str,
                 station_lines_file_path: str,
                 connections_file_path: str,
                 block_section_file_path: str,
                 train_master_file_path: str,
                 block_section_lines_path:str,
                 obj_1,
                 junction_blocks=[],border_station="SS", flex_window=600):
        #("Check_1") #Check1
        all_trains = [_normalize_train_id(t) for t in all_trains]
        blocked_trains = [_normalize_train_id(t) for t in blocked_trains]
        current_batch_trains = [_normalize_train_id(t) for t in current_batch_trains]

        #Data Preprocessing part
        self.dataloader=DataLoader(
                 filtered_train_schedule_file_path,
                 station_lines_file_path ,
                 connections_file_path,
                 block_section_file_path ,
                 train_master_file_path,
                 block_section_lines_path,all_trains)
        
        #print("Check_2") #Check2
        self.overlapping_train_pairs=[]
        blocked_trains_timetable=blocked_trains_timetable
        self.blocked_variables=blocked_variables
        self.current_batch_trains=current_batch_trains
        self.all_trains=all_trains
        self.junction_blocks=junction_blocks
        self.border_station=border_station

        #No. of trains in to be blocked
        list_temp=[]
        for key in list(blocked_variables['Entry_Timings'].keys()):
            train_temp, loc=key
            list_temp.append(train_temp)
        #print("Count of trains to be blocked",len(set(list_temp)))
        #print("Count of trains to be blocked", len(blocked_trains))
        print("Count of trains to be considered inside incremental ", len(self.all_trains))
        print("Count of trains in current batch incremental", len(self.current_batch_trains))
        


        
        #Formatting the data to make it compatible with MIP model
        self.dataloader.modify_data_mip()

        #Storing the extracted data in a dictionary 
        self.data_dict=self.dataloader.data
        
        #List for storing conflicts
        self.callback_list=[]
        #Dataframes for line connections and schedule of filtered trains
        self.df_line_connection=pd.read_csv(connections_file_path, low_memory=False)
        self.df_train_visualisation= pd.read_csv(filtered_train_schedule_file_path, low_memory=False)

        # Extracting specific data lists to be used later
        self.trains=self.data_dict['trains']   #List of Trains
        self._blocked_trains=blocked_trains
        self.trains=[]
        for train in self.current_batch_trains:
            self.trains.append(train)
        for train in self._blocked_trains:
            self.trains.append(train)  

        self.stations=self.data_dict['train_stations_route'] #Dictionary with train as key and its stations as value
        self.Stations=self.stations # Creating a copy of stations dictionary
        self.halt_time= self.data_dict['train_station_halttime'] #Dictionary of dictionary with train as first key, station as second key and halttime as value
        self.halt_time_new= self.data_dict['train_station_halttime_new'] #Dictionary of dictionary for new values of halttime
        self.travel_time=self.data_dict['train_block_min_travel_time'] #Dictionary of dictionary with train as first key, block as second key and minimum travel time as value
        self.blocks= self.data_dict['train_blocks_route'] #Dictionary of dictionary with train as first key and station as second key
        self.start_time= self.data_dict['train_starting_time'] #Dictionary with train as keys and starting time as values
        self.station_lines=self.data_dict['station_lines_count'] #Dictionary with station as key and count of station lines as value
        self.block_lines=self.data_dict['block_lines_count'] #Dictionary with block as key and count of block lines as value
        self.platform_lines=self.data_dict['station_platform_lines'] #Dictionary with station as key and the a list of binary numbers indicating which line has platform
        self.stops=self.data_dict['train_platforms_route'] #Dictionary with train as key and stations where the train will stop as platforms
        self.valid_connections=self.data_dict['valid_connection'] # Dictionary with (station, block) or (block, station) as key and list of valid connections as values
        self.super_blocks= self.data_dict['super_blocks'] #Dictionary with super blocks as keys and list of smaller block sections as values
        self.block_length=self.data_dict['block_length']  
        self.engg_allowance=self.data_dict['engg_allowance']
        self.traffic_allowance=self.data_dict['traffic_allowance']
        self.flex_window=flex_window 
        self.obj_1=obj_1
        self.valid_lines=self.data_dict['valid_lines']
        self.day_movement=self.data_dict['day_movement']


        #This part rechecks the connections 
        for train in self.all_trains + self._blocked_trains:
            route=[]
            #print(train)
            train,day_=train
            #print(len(stations[train]), len(blocks[train]))
            for i in range(len(self.stations[train])-1):
                route.append(self.stations[train][i])
                route.append(self.blocks[train][i])
            route.append(self.stations[train][-1])
            #print(route,"#")
            for i in range(len(route)-1):
                if(i%2==0):
                    station=route[i]
                    block=route[i+1]
                    if( block==self.df_train_visualisation[self.df_train_visualisation['MAVBLCKSCTN']==block]['MAVCOABLCKSCTN'].unique()[0]):
                        df_temp=self.df_line_connection[(self.df_line_connection['MAVSTTNCODE']==station) & (self.df_line_connection['MAVBLCKSCTN']==block)]
                        lis= [(x,y) for (x,y) in zip(df_temp['MANSTTNLINENUMB'].to_list(), df_temp['MANBSLINENUMB'].to_list())]
                        if(len(lis)!=0):
                            
                            self.data_dict['valid_connection'][(station, block)]=lis
                            #print(station, block, data_dict['valid_connection'][(station, block)])
                        
                    else:

                            super_block=self.df_train_visualisation[self.df_train_visualisation['MAVBLCKSCTN']==block]['MAVCOABLCKSCTN'].unique()[0]
                            if(station==super_block.split('-')[0]):
                                df_temp=self.df_line_connection[(self.df_line_connection['MAVSTTNCODE']==station) & (self.df_line_connection['MAVBLCKSCTN']==super_block)]
                                lis=[(x,y) for (x,y) in zip(df_temp['MANSTTNLINENUMB'].to_list(), df_temp['MANBSLINENUMB'].to_list())]
                            else:
                                lis=[(x,x) for x in self.df_line_connection[self.df_line_connection['MAVBLCKSCTN']==super_block]['MANBSLINENUMB'].unique()]
                            self.data_dict['valid_connection'][(station, block)]=lis
                            #print(station, block, data_dict['valid_connection'][(station, block)])
                            
                else:
                    block=route[i]
                    station=route[i+1]
                    if( block==self.df_train_visualisation[self.df_train_visualisation['MAVBLCKSCTN']==block]['MAVCOABLCKSCTN'].unique()[0]):
                        df_temp=self.df_line_connection[(self.df_line_connection['MAVSTTNCODE']==station) & (self.df_line_connection['MAVBLCKSCTN']==block)]
                        lis= [(x,y) for (x,y) in zip( df_temp['MANBSLINENUMB'].to_list(),df_temp['MANSTTNLINENUMB'].to_list())]
                        if(len(lis)!=0):
                            
                            self.data_dict['valid_connection'][(block, station)]=lis
                            
                    else:

                            super_block=self.df_train_visualisation[self.df_train_visualisation['MAVBLCKSCTN']==block]['MAVCOABLCKSCTN'].unique()[0]
                            if(station==super_block.split('-')[1]):
                                df_temp=self.df_line_connection[(self.df_line_connection['MAVSTTNCODE']==station) & (self.df_line_connection['MAVBLCKSCTN']==super_block)]
                                lis=[(y,x) for (x,y) in zip(df_temp['MANSTTNLINENUMB'].to_list(), df_temp['MANBSLINENUMB'].to_list())]
                            else:
                                lis=[(x,x) for x in self.df_line_connection[self.df_line_connection['MAVBLCKSCTN']==super_block]['MANBSLINENUMB'].unique()]
                            self.data_dict['valid_connection'][( block, station)]=lis
                            
        #Defining the model
        #self.model=Model("Timetable")
        self.model = cp_model.CpModel()
            

    #Function to add decision variables to the model along with defining the model
    def add_decision_variable(self):
         #1. DVs for a train to choose line connections at different nodes (stations and block sections)
            self.Choice_Connection={} # Dictionary of dictionaries with train as 1st key and (statio, block section) pair as 2nd key and binary list of line connections as the value
            #print("Count of trains while adding variable", len(self.trains))
            for train in self.trains: #Containing both blocked and current batch
                train, day=train
                train=int(train)
                day=int(day)
                train_name=str(train)+"_"+str(day)
                #print("Train Details",train_name, train, type(train), day, type(day))
                self.Choice_Connection[train_name]={}
                prev_block="-1"
                #print("Count of stations inside the adding variable section", len(self.stations[train][:-1]))
                for station, block in zip(self.stations[train][:-1], self.blocks[train]):
                    if(prev_block!="-1"): #Not the first station
                        self.Choice_Connection[train_name][(prev_block, station)] = {i: self.model.NewBoolVar(f"Choice_{train}_{prev_block}_{station}_{i}") 
                        for i in range( len(self.valid_connections[(prev_block, station)]))}

                    prev_block=block
                    self.Choice_Connection[train_name][(station, block)]= {i: self.model.NewBoolVar( f"Choice_{train}_{station}_{block}_{i}") 
                    for i in range( len(self.valid_connections[(station, block)]))}         
    
                if(prev_block!="-1"):
                  self.Choice_Connection[train_name][(prev_block, self.stations[train][-1])]= {i:self.model.NewBoolVar(f"Choice_{train}_{prev_block}_{self.stations[train][-1]}_{i}") 
                        for i in range( len(self.valid_connections[(prev_block, self.stations[train][-1])]))}


            #Adding he decision variable at starting station for trains which are neither in current or blocked 
            for train in self.all_trains:
                   if train in self.trains:
                     continue
                   train, day=train
                   train=int(train)
                   day=int(day)
                   train_name=str(train)+"_"+str(day)
                   #print("Train Details",train_name, train, type(train), day, type(day))
                   self.Choice_Connection[train_name]={}
                   station_temp=self.stations[train][0]
                   block_temp=self.blocks[train][0]
                   self.Choice_Connection[train_name][(station_temp, block_temp)]= {i:self.model.NewBoolVar( f"Choice_{train}_{station_temp}_{block_temp}_{i}") 
                    for i in range( len(self.valid_connections[(station_temp, block_temp)]))}            
         
         #2. DVs to choose the time of entry in a node
            self.Entry_Timings={} #Dictionary of dictionaries with train as 1st key and statiion/block as 2nd key with entry time as value
            self.Exit_Timings={} #Dictionary of dictionaries with train as 1st key and statiion/block as 2nd key with exit time as value
            self.Line_Assigned={} #Dictionary of dictionaries with train as 1st key and station/block as 2nd key with line assigned as value
            self.Interval={}
            self.Duration={}
            self.time_horizon=86400*21
            for train in self.trains: #Containing both blocked and current batch
                train, day=train
                train=int(train)
                day=int(day)
                train_name=str(train)+"_"+str(day)
                #print("Train Details",train_name, train, type(train), day, type(day))
                self.Entry_Timings[train_name]={}
                self.Exit_Timings[train_name]={}
                self.Line_Assigned[train_name]={}
                self.Duration[train_name]={}
                self.Interval[train_name]={}
                prev_block="-1"
                for station, block in zip(self.stations[train][:-1], self.blocks[train]):

                    self.Entry_Timings[train_name][station]= self.model.NewIntVar(0,self.time_horizon,f"Entry_Time_{train_name}_{station}")
                    if(prev_block!="-1"):
                        self.model.Add(self.Exit_Timings[train_name][prev_block]==self.Entry_Timings[train_name][station])
                    self.Entry_Timings[train_name][block]= self.model.NewIntVar(0,self.time_horizon,f"Entry_Time_{train_name}_{block}")
                    self.Exit_Timings[train_name][block]= self.model.NewIntVar(0,self.time_horizon,f"Exit_Time_{train_name}_{block}")
                    self.Exit_Timings[train_name][station]=self.model.NewIntVar(0,self.time_horizon,f"Exit_Time_{train_name}_{station}")
                    self.model.Add(self.Exit_Timings[train_name][station]==self.Entry_Timings[train_name][block])
                    prev_block=block
                    self.Line_Assigned[train_name][station]=self.model.NewIntVar(1,100,f"Line_{train_name}_{station}")
                    self.Line_Assigned[train_name][block]=self.model.NewIntVar(1,100,f"Line_{train_name}_{block}")
                    self.Duration[train_name][station] = self.model.NewIntVar(0,14400,f"Duration_{train_name}_{station}")
                    self.Duration[train_name][block] = self.model.NewIntVar(0,14400,f"Duration_{train_name}_{block}")
                    self.Interval[train_name][station]=self.model.NewIntervalVar(self.Entry_Timings[train_name][station],self.Duration[train_name][station],
                                                                                 self.Exit_Timings[train_name][station], f"Interval_{train_name}_{station}")
                    
                    self.Interval[train_name][block]=self.model.NewIntervalVar(self.Entry_Timings[train_name][block],self.Duration[train_name][block],
                                                                                 self.Exit_Timings[train_name][block], f"Interval_{train_name}_{block}")
                    
                self.Entry_Timings[train_name][self.stations[train][-1]]= self.model.NewIntVar(0,self.time_horizon,f"Entry_Time_{train_name}_{self.stations[train][-1]}")
                self.Exit_Timings[train_name][self.stations[train][-1]]= self.model.NewIntVar(0,self.time_horizon,f"Exit_Time_{train_name}_{self.stations[train][-1]}")
                if(prev_block!="-1"):
                   self.model.Add(self.Exit_Timings[train_name][prev_block]==self.Entry_Timings[train_name][self.stations[train][-1]] )              
                self.Line_Assigned[train_name][self.stations[train][-1]]= self.model.NewIntVar(1,100,f"Line_{train_name}_{self.stations[train][-1]}")
                self.Duration[train_name][self.stations[train][-1]] = self.model.NewIntVar(0,14400,f"Duration_{train_name}_{self.stations[train][-1]}")
                self.Interval[train_name][self.stations[train][-1]]=self.model.NewIntervalVar(self.Entry_Timings[train_name][self.stations[train][-1]],self.Duration[train_name][self.stations[train][-1]],
                                                                                 self.Exit_Timings[train_name][self.stations[train][-1]], f"Interval_{train_name}_{self.stations[train][-1]}")
 
            #All trains except the current batch of trains and the trains already blocked
            for train in self.all_trains:
                if train in self.trains:
                    continue
                #print("adding more")
                train, day=train
                train=int(train)
                day=int(day)
                train_name=str(train)+"_"+str(day)
                #print("Train Details",train_name, train, type(train), day, type(day))
                self.Entry_Timings[train_name]={}
                self.Exit_Timings[train_name]={}  
                self.Duration[train_name]={}
                self.Interval[train_name]={}            
                self.Entry_Timings[train_name][self.stations[train][0]]= self.model.NewIntVar(0,self.time_horizon,f"Entry_Time_{train_name}_{self.stations[train][0]}")
                self.Exit_Timings[train_name][self.stations[train][0]]= self.model.NewIntVar(0,self.time_horizon,f"Exit_Time_{train_name}_{self.stations[train][0]}")
                self.Entry_Timings[train_name][self.blocks[train][0]]= self.model.NewIntVar(0,self.time_horizon,f"Entry_Time_{train_name}_{self.blocks[train][0]}")
                self.Exit_Timings[train_name][self.blocks[train][0]]= self.model.NewIntVar(0,self.time_horizon,f"Exit_Time_{train_name}_{self.blocks[train][0]}")
                self.Duration[train_name][self.stations[train][0]] = self.model.NewIntVar(0,14400,f"Duration_{train_name}_{self.stations[train][0]}")
                self.Interval[train_name][self.stations[train][0]]=self.model.NewIntervalVar(self.Entry_Timings[train_name][self.stations[train][0]],self.Duration[train_name][self.stations[train][0]],
                                                                                 self.Exit_Timings[train_name][self.stations[train][0]], f"Interval_{train_name}_{self.stations[train][0]}")
                self.Duration[train_name][self.blocks[train][0]] = self.model.NewIntVar(0,14400,f"Duration_{train_name}_{self.blocks[train][0]}")
                self.Interval[train_name][self.blocks[train][0]]=self.model.NewIntervalVar(self.Entry_Timings[train_name][self.blocks[train][0]],self.Duration[train_name][self.blocks[train][0]],
                                                                                 self.Exit_Timings[train_name][self.blocks[train][0]], f"Interval_{train_name}_{self.blocks[train][0]}")
 


    def add_constraints(self): 
            #Modifying trains to contain only the current batch
            #self.trains=self.current_batch_trains
            #Modifying all trains to contain blocked trains as well
            self.all_trains=self.trains+self._blocked_trains 
            #print(self.trains)

            #1. End of one connections is the start of the next connection
            print("Count of trains while adding constraints", len(self.all_trains))
            for train in self.all_trains:

                    train, day = train
                    train = int(train)
                    day = int(day)
                    train_name = str(train) + "_" + str(day)

                    keys = list(self.Choice_Connection[train_name].keys())

                    # Boundary trains don't have Line_Assigned
                    if train_name not in self.Line_Assigned:
                          continue

                    train_nodes = list(self.Line_Assigned[train_name].keys())

                    for i in range(len(keys)):
                          self.valid_connections[keys[i]] = [
                          (int(a), int(b))
                          for (a, b) in self.valid_connections[keys[i]]]

                          line_1 = self.model.NewIntVar(1, 100,f"First_Line_Chosen_{train_name}_{i}")
                          line_2 = self.model.NewIntVar(1, 100,f"Second_Line_Chosen_{train_name}_{i}")
                          line_3 = self.model.NewIntVar(1, 100,f"Following_Line_Chosen_{train_name}_{i}")

                          #print(keys[i], self.valid_connections[keys[i]])
                          #print(keys[i], self.Choice_Connection[train_name][keys[i]])
                          #print()
                        # Constraint 1: Exactly one connection
                          self.model.Add(sum(self.Choice_Connection[train_name][keys[i]].values()) == 1)
                        

                        # Constraint 2: First line
                          self.model.Add(line_1 ==sum(self.valid_connections[keys[i]][j][0] *self.Choice_Connection[train_name][keys[i]][j]
                          for j in range(len(self.Choice_Connection[train_name][keys[i]].values()))))

                          self.model.Add(self.Line_Assigned[train_name][train_nodes[i]]== line_1)

                        # Constraint 3: Second line
                          self.model.Add(line_2 ==sum(self.valid_connections[keys[i]][j][1] *self.Choice_Connection[train_name][keys[i]][j]
                          for j in range(len(self.Choice_Connection[train_name][keys[i]].values()))))

                        # Last node
                          if i == len(keys) - 1:
                              self.model.Add(self.Line_Assigned[train_name][train_nodes[i + 1]]== line_2)

                        # Adjacent connections
                          if i < len(keys) - 1:
                               self.model.Add(line_3 ==sum(self.valid_connections[keys[i + 1]][j][0] *self.Choice_Connection[train_name][keys[i + 1]][j]
                               for j in range(len(self.Choice_Connection[train_name][keys[i + 1]].values()))))

                               self.model.Add(line_2 == line_3)
         
            #2. Constraint on the time spent in a particular node
            for train in self.all_trains:
                train, day=train
                train=int(train)
                day=int(day)
                #Variable for calculating distance frm origin. When a train's route is solved in pieces
                #(segments), DISTANCE_OFFSET carries the counter's value at the start of this piece so the
                #25 km allowance rule matches the undecomposed model; empty by default = starts at 0.
                distance_covered=DISTANCE_OFFSET.get(train, 0)
                train_name=str(train)+"_"+str(day)
                #print("Train Details",train_name, train, type(train), day, type(day))
                nodes=list(self.Entry_Timings[train_name].keys())
                if(len(nodes)==0):
                    continue
                for i in range(len(nodes)):
                    
                    #For Station
                    if(i%2==0):
                        
                        #Constraint to ensure that difference between entry time at a station and entry time of next block is atleast equal to halt time 
                        #self.model.Add(self.Entry_Timings[train_name][nodes[i+1]]>=self.Entry_Timings[train_name][nodes[i]]+self.halt_time[train][nodes[i]])#+math.ceil(180*self.halt_time[train][nodes[i]]/(1+self.halt_time[train][nodes[i]])))
                        if(i<len(nodes)-1):
                          self.model.Add(self.Entry_Timings[train_name][nodes[i+1]]>=self.Entry_Timings[train_name][nodes[i]]+self.halt_time_new[train][nodes[i]])
                        self.model.Add(self.Exit_Timings[train_name][nodes[i]]>=self.Entry_Timings[train_name][nodes[i]]+self.halt_time_new[train][nodes[i]])
                        #print("Old vs New Halt Time",train, nodes[i],  self.halt_time[train][nodes[i]], self.halt_time_new[train][nodes[i]])
                        #self.model.add(self.Entry_Timings[train][nodes[i+1]]==self.Entry_Timings[train][nodes[i]]+self.halt_time[train][nodes[i]])
                    
                    #For block
                    else:
                        #Constraint to ensure that difference between entry time at a block and entry time of next station is atleast equal to travel time 
                        eng_allowance= (int)((self.block_length[nodes[i]]*480)/100)
                        traffic_allowance= (int)((self.block_length[nodes[i]]*480)/100)
                        
                        #Initialising engineering and traffic allowance
                        #eng_allowance= 0
                        #traffic_allowance=0
                        
                        #Updating the distance and allowances accordingly
                        distance_covered+=self.block_length[nodes[i]]
                        if(distance_covered>=25):
                              eng_allowance=60
                              traffic_allowance=60
                              distance_covered-=25
                        #print("Allowances",distance_covered, eng_allowance)
                        #Checking if train has halted at the previous station
                        lb=1  #Lower bound 
                        ub=20000 #Upper Bound 
                        z_halt=self.model.NewBoolVar(f"Halt_Indicator_{train_name}_{nodes[i-1]}")#Binary variable to check if train is halting
                        z_halt_next= self.model.NewBoolVar(f"Halt_Indicator_{train_name}_{nodes[i+1]}")
                        if(self.halt_time[train][nodes[i-1]]>=ub):
                            print("Halt time", self.halt_time[train][nodes[i-1]])
                        
                        self.model.Add(self.halt_time[train][nodes[i-1]]>=lb*z_halt)
                        self.model.Add(self.halt_time[train][nodes[i-1]]<=ub*z_halt)
                        self.model.Add(self.halt_time[train][nodes[i+1]]>=lb*z_halt_next)
                        self.model.Add(self.halt_time[train][nodes[i+1]]<=ub*z_halt_next)
                        
                        origin_acceleration=0
                        if(i==1):
                            origin_acceleration=0
                        #print(eng_allowance, (self.block_length[nodes[i]]*480)/100 )
                        if(nodes[i] not in self.junction_blocks):
                             self.model.Add(self.Entry_Timings[train_name][nodes[i+1]]>=self.Entry_Timings[train_name][nodes[i]]+self.travel_time[train][nodes[i]]+0*z_halt+0*z_halt_next+origin_acceleration+ eng_allowance+traffic_allowance)
                        
                    self.model.Add(self.Exit_Timings[train_name][nodes[i]] ==self.Entry_Timings[train_name][nodes[i]] +self.Duration[train_name][nodes[i]])


            #3. Constraint to fix the entry time
            if(self.obj_1!=None):
               train_num_list=[train_name.split("_")[0] for train_name in self.obj_1['Entry_Timings'].keys()]
            for train in self.all_trains:
                train, day=train
                train=int(train)
                day=int(day)
                train_name=str(train)+"_"+str(day)
                if(self.obj_1!=None):
                   if (train_name in self.obj_1['Entry_Timings'].keys()):
                        #A train whose entry here is pinned by an earlier segment must be exempt from its own
                        #origin window: the pinned value is a mid-route time that may legitimately sit far outside
                        #+/-flex_window of this station's scheduled time. The test used to name only the segment's
                        #border station, but a train travelling a spur is pinned at a different shared station
                        #(it never passes the border station), so it kept the window and the two constraints
                        #contradicted each other -- segment 96 of the 251-segment list was infeasible for exactly
                        #this reason. Exempt it whenever ANY node it occupies here was decided earlier, which is
                        #precisely when scheduling() applies a pin. For a train on the trunk the border station is
                        #that node, so nothing changes.
                        prev_nodes=self.obj_1['Entry_Timings'][train_name].keys()
                        if any(node in prev_nodes for node in self.Entry_Timings[train_name].keys()):
                           print("Not fixing entry time for train", train_name, self.border_station)
                           continue
                   #if(train_name.split("_")[0] in train_num_list ):
                           #print("Not fixing entry time for train", train_name, self.border_station)
                           #continue
                if train_name in FIXED_TRAINS:
                    continue
                origin_node= list(self.Entry_Timings[train_name].keys())[0]
                #print("Entry Time", train_name, self.start_time[train], day)
                self.model.Add(self.Entry_Timings[train_name][origin_node] >= (self.start_time[train]+86400*day-self.flex_window))
                self.model.Add(self.Entry_Timings[train_name][origin_node] <= (self.start_time[train]+86400*day+self.flex_window))


            #4. Constraint for no overlap

            #Dictionary storing the presence boolean for every (train, node, line)
            #The boolean is 1 if the train is using that line at that given node
            self.Line_Present={}

            # Dictionary storing the optional intervals for (train, node, line)
            # Each optional interval becomes active if the corresponding line present is 1
            self.Optional_Intervals={}
            
            for train in self.all_trains:
                train, day= train
                train=int(train)
                day=int(day)
                train_name=str(train)+"_"+str(day)
                if train_name not in self.Line_Assigned:
                      print("Skipping", train_name)
                      continue
                
                #Initialising the Line_Present and Optional Intervals for train names
                self.Line_Present[train_name] = {}
                self.Optional_Intervals[train_name] = {}

                for node in self.Entry_Timings[train_name]:
                  self.Optional_Intervals[train_name][node]={}
                  self.Line_Present[train_name][node] = {}

                  for ind in range(7):

                    if(self.day_movement[int(train_name.split("_")[0])][ind]==1):
                                         

                       #All feasible lines at this node
                       
                       feasible_lines = self.valid_lines[node]

                       presence_literals = []

                       for line in feasible_lines:

                          if line not in self.Optional_Intervals[train_name][node].keys():
                               self.Optional_Intervals[train_name][node][line]=[]

                                    
                          # Boolean indicating whether this train occupies this particular line
                          p= self.model.NewBoolVar(f"Present_{train_name}_{node}_{line}")
                          self.Line_Present[train_name][node][line]=p
                          
                          #If interval is active, assigned line must equal this line
                          self.model.Add(self.Line_Assigned[train_name][node]==line).OnlyEnforceIf(p)

                          #If interval is inactive, assigned line must not equal this line
                          self.model.Add(self.Line_Assigned[train_name][node]!=line).OnlyEnforceIf(p.Not())



                          # Creating an interval variable which gets activated only if p is True
                          interval= self.model.NewOptionalIntervalVar( self.Entry_Timings[train_name][node]+ind*86400,
                                                                       self.Duration[train_name][node],
                                                                       self.Exit_Timings[train_name][node]+ind*86400,
                                                                       p,f"Interval_{train_name}_{node}_{line}_{ind}")
                          
                          interval_2= self.model.NewOptionalIntervalVar(self.Entry_Timings[train_name][node]+ind*86400+604800,
                                                                        self.Duration[train_name][node],
                                                                        self.Exit_Timings[train_name][node]+604800+ind*86400,
                                                                        p,f"Interval_Week_Up_{train_name}_{node}_{line}_{ind}")
                          
                          #Assigning the interval variable
                          self.Optional_Intervals[train_name][node][line].append(interval)
                          self.Optional_Intervals[train_name][node][line].append(interval_2)

                          #if(train_name=='22940_0' and node=='BGN-YAD'):
                                   # print("Name,node,line,day",train_name, node, line,ind)
                                   # print(interval)
                                   # print(interval_2)

                          #if(train_name=='20823_0' and node=='BGN-YAD'):
                                   # print("Name,node,line,day",train_name, node, line,ind)
                                   # print(interval)
                                   # print(interval_2)
                                                                            
                          presence_literals.append(p)

                       #Exactly one feasible line must be chosen
                       #self.model.AddExactlyOne(presence_literals)

            intervals_per_resource={}
            for train_name in self.Optional_Intervals:
                 for node in self.Optional_Intervals[train_name]:
                       for line, interval in self.Optional_Intervals[train_name][node].items():
                            #Canonicalize node
                            if "-" in node:
                                    node_key = "-".join(sorted(node.split("-")))
                            else:
                                    node_key = node

                            key = (node_key, line)
                            if key not in intervals_per_resource:
                               intervals_per_resource[key]=[]
                            
                            for inter in interval:
                               #if(key==('BGN-YAD',2)):
                                    #print(key, inter)
                               intervals_per_resource[key].append(inter)

            for key, intervals in intervals_per_resource.items():
                     if(len(intervals)>1):
                         node, line= key
                         self.model.AddNoOverlap(intervals)



            #5. Constraint for relating line with connection
            self.LineVars = {}
            for train1 in self.all_trains:
                train1, day1=train1
                train1=int(train1)
                day1=int(day1)
                train_name_1=str(train1)+"_"+str(day1)
                #print("Train Details",train_name_1, train1, type(train1), day1, type(day1))
                for train2 in self.all_trains:
                    train2, day2=train2
                    train2=int(train2)
                    day2=int(day2)
                    train_name_2=str(train2)+"_"+str(day2)
                    #print("Train Details",train_name_2, train2, type(train2), day2, type(day2))
                    if train_name_1 <= train_name_2:
                        continue
                    #print("Adding auxillary variables")
                    route1 = list(self.Choice_Connection[train_name_1].keys()) #List of (station, block) pairs and vice versa through which the train1 passes
                    route2 = list(self.Choice_Connection[train_name_2].keys()) #List of (station, block) pairs and vice versa through which the train2 passes
                    if(len(route1)==0 or len(route2)==0):
                        continue
                    station_1 = {route1[i][0]: route1[i] for i in range(len(route1)) if i % 2 == 0} #Dictionary with stations as keys and (station, block) pair as value for train1
                    station_1[route1[-1][1]] = route1[-1]
                    blocks_1 = {route1[i][1]: route1[i] for i in range(len(route1)) if i % 2 == 0} #Dictionary with blocks as keys and (station, block) pair as value for train1

                    station_2 = {route2[i][0]: route2[i] for i in range(len(route2)) if i % 2 == 0} #Dictionary with stations as keys and (station, block) pair as value for train1
                    station_2[route2[-1][1]] = route2[-1]
                    blocks_2 = {route2[i][1]: route2[i] for i in range(len(route2)) if i % 2 == 0} #Dictionary with blocks as keys and (station, block) pair as value for train2

                    

                    common_stations = [s for s in station_1 if s in station_2] #Common stations in train1 and train2
                    common_blocks = [b for b in blocks_1 if b in blocks_2 or "-".join(b.split("-")[::-1]) in blocks_2] #Common blocks in train1 and train2
                    
                    for station in common_stations:

                      # Line position variables
                      line_1 = self.model.NewIntVar(1,100, f"line_{train_name_1}_{station}")
                      line_2 = self.model.NewIntVar(1,100, f"line_{train_name_1}_{station}")
                      self.LineVars[(train_name_1, station)] = line_1
                      self.LineVars[(train_name_2, station)] = line_2
              
                      # Train 1
                      if station == list(station_1.keys())[-1]:

                         self.model.Add(line_1 ==sum(self.valid_connections[station_1[station]][j][1] *self.Choice_Connection[train_name_1][station_1[station]][j]
                                                     for j in range(len(self.Choice_Connection[train_name_1][station_1[station]]))))
                      else:

                         self.model.Add(line_1 ==sum(self.valid_connections[station_1[station]][j][0] *self.Choice_Connection[train_name_1][station_1[station]][j]
                                                     for j in range(len(self.Choice_Connection[train_name_1][station_1[station]]))))

                      # Train 2
                      if station == list(station_2.keys())[-1]:

                          self.model.Add(line_2 ==sum(self.valid_connections[station_2[station]][j][1] *self.Choice_Connection[train_name_2][station_2[station]][j]
                                                      for j in range(len(self.Choice_Connection[train_name_2][station_2[station]]))))

                      else:

                          self.model.Add(line_2 ==sum(self.valid_connections[station_2[station]][j][0] *self.Choice_Connection[train_name_2][station_2[station]][j]
                                                      for j in range(len(self.Choice_Connection[train_name_2][station_2[station]]))))
         
                    for block in common_blocks:
                        if(len(common_stations)==0):
                            continue
                        block1 = block
                        block2 = block

                        #Checking whether both the trains are going in same direction
                        s1=list(station_2.keys()).index(common_stations[0])
                        s2=list(station_2.keys()).index(common_stations[-1])
                        if(s1>s2):
                            block2 = "-".join(block.split("-")[::-1])
                        
                        if(s1==s2 and block2 not in blocks_2.keys()):
                            block2 = "-".join(block.split("-")[::-1])

                        #print(s1,s2,station_2, common_stations, common_blocks)
                        line_1 = self.model.NewIntVar(1,100,f"line_{train_name_1}_{block1}")
                        line_2 = self.model.NewIntVar(1,100,f"line_{train_name_1}_{block2}")
                        #print(blocks_2.keys(),block2)
                        self.model.Add(line_1== sum(self.valid_connections[blocks_1[block1]][j][1] * self.Choice_Connection[train_name_1][blocks_1[block1]][j] for j in range(len(self.Choice_Connection[train_name_1][blocks_1[block1]]))))
                        self.model.Add(line_2== sum(self.valid_connections[blocks_2[block2]][j][1] * self.Choice_Connection[train_name_2][blocks_2[block2]][j] for j in range(len(self.Choice_Connection[train_name_2][blocks_2[block2]]))))
                        self.LineVars[(train_name_1, block1)] = line_1 #Storing the choice of line for train1 at block
                        self.LineVars[(train_name_2, block2)] = line_2 #Storing the choice of line for train2 at block


    

if __name__ == "__main__":
    filtering=Filtering([],r'/home/apurv/timetabling/Time_Tabling/precisionTimetabling/Data/Time Tabling CRIS/01_May_2025/Train_Master.csv',
            r'/home/apurv/timetabling/Time_Tabling/CP_model/Train_Schedule_Visualisation_4.csv')

    #filtering=Filtering([],r'C:\Users\Asus\Documents\Railways Project\Time Tabling\precisionTimetabling\Data\Time Tabling CRIS\01_May_2025\Train_Master.csv',
                        #r'C:\Users\Asus\Documents\Railways Project\Time Tabling\CP model\Train_Schedule_Visualisation_4.csv')

    list_of_trains=filtering.final_train_list[:] 
    days_of_movement=filtering.days 
    daywise_list=filtering.daywise_list



    Entry_Timings={}
    Exit_Timings={}
    Connection_Choice={}
    trains=[]
    blocked_variables={'Entry_Timings':Entry_Timings,'Exit_Timings':Exit_Timings, 'Connection_Choice':Connection_Choice, 'Trains':trains}

    #Hyperparamater for the no. of batches
    num_batches=1
    #List for storing the batched
    batches=[]
    #List of all trains which have no been scheduled yet
    all_trains=[]
    #Batching on basis of Time of Entry of Trains
    for i in range(num_batches):
        batches.append(list_of_trains[i*(len(list_of_trains))//num_batches:(i+1)*(len(list_of_trains))//num_batches])
    #Building the list of all trains
    for i in range(num_batches):
        for train in batches[i]:
            all_trains.append(train)

    #print("All trains", all_trains)

    #Batching on basis of Train Type
    df_trainmaster= pd.read_csv(r'/home/apurv/timetabling/Time_Tabling/precisionTimetabling/Data/Time Tabling CRIS/01_May_2025/Train_Master.csv',
                                low_memory=False)

    #df_trainmaster= pd.read_csv(r'C:\Users\Asus\Documents\Railways Project\Time Tabling\precisionTimetabling\Data\Time Tabling CRIS\01_May_2025\Train_Master.csv',
                                #low_memory=False)
    '''batches=[]
    train_types={1:['SUB'] , 2:['VNDB'], 3:['RAJ','SHT','TEJ'], 4:['DRNT','SUF'], 5:['AMTB', 'GBR','JSH','MEX'],
                6:['DMU', 'EMU', 'MEMU'], 7:['PAS'], 8:['TOD'],9:['PEXP'], 10:['TRST'], 11:['EYRK']}
    train_priority={}
    for key in reversed(list(train_types.keys())):
        current_type=train_types[key]
        batches.append([])
        for train in list_of_trains:
            train_priority[train]=df_trainmaster[df_trainmaster['MAVTRAINNUMBER']==str(train)]['MAVTRAINTYPE'].to_list()[0]
            if(train_priority[train] in current_type):
                batches[len(batches)-1].append(train)
                if(len(batches[len(batches)-1])==50):
                    batches.append([])'''


    #print("Batches",batches)
    #Total no. of batches
    num_batches=len(batches)
    #List of blocked trains
    blocked_trains=[]
    #Dataframe for storing info on blocked trains
    blocked_trains_timetable=pd.DataFrame(columns=['Train', 'Prev_Block', 'Prev_Block_Line', 'Station','Station_Line','Next_Block', 'Next_Block_Line','Entry_Time', 'Exit_Time'])
    flag_prev_time_table=False
    batch_pos=0
    print("Initial Number of batches", num_batches)


    while(batch_pos<num_batches):
        if(len(batches[batch_pos])==0):
            continue    
        #print("Current batch position and total no. of batches", batch_pos, num_batches )
        
        #if(flag_prev_time_table):
            #blocked_trains_timetable=pd.read_excel(r"C:\Users\Asus\Documents\Railways Project\Time Tabling\CP model\MIP_Intermediate_Output_latest.xlsx")
            #print("Shape of previous timetable", blocked_trains_timetable.shape)
        
        flag_prev_time_table=True
        obj=MIP_Heuristic(all_trains, blocked_trains,blocked_variables,batches[batch_pos],blocked_trains_timetable,r'/home/apurv/timetabling/Time_Tabling/CP_model/Train_Schedule_Visualisation_4.csv',
                        r'/home/apurv/timetabling/Time_Tabling/precisionTimetabling/Data/Time Tabling CRIS/01_May_2025/Station_Line.csv',
                r'/home/apurv/timetabling/Time_Tabling/precisionTimetabling/Data/Time Tabling CRIS/01_May_2025/Line_Connections_4.csv',
                r'/home/apurv/timetabling/Time_Tabling/precisionTimetabling/Data/Time Tabling CRIS/01_May_2025/Blocksctn_HWH.csv',
                r'/home/apurv/timetabling/Time_Tabling/precisionTimetabling/Data/Time Tabling CRIS/01_May_2025/Train_Master.csv',
                r'/home/apurv/timetabling/Time_Tabling/precisionTimetabling/Data/Time Tabling CRIS/01_May_2025/Blocksctn_Line.csv')

        #obj=MIP_Heuristic(all_trains, blocked_trains,blocked_variables,batches[batch_pos],blocked_trains_timetable,r'C:\Users\Asus\Documents\Railways Project\Time Tabling\CP model\Train_Schedule_Visualisation_4.csv',
                                    #r'C:\Users\Asus\Documents\Railways Project\Time Tabling\precisionTimetabling\Data\Time Tabling CRIS\01_May_2025\Station_Line.csv',
                                    #r'C:\Users\Asus\Documents\Railways Project\Time Tabling\precisionTimetabling\Data\Time Tabling CRIS\01_May_2025\Line_Connections_4.csv',
                                        #r'C:\Users\Asus\Documents\Railways Project\Time Tabling\precisionTimetabling\Data\Time Tabling CRIS\01_May_2025\Blocksctn.csv',
                    #r'C:\Users\Asus\Documents\Railways Project\Time Tabling\precisionTimetabling\Data\Time Tabling CRIS\01_May_2025\Train_Master.csv',
                    #r'C:\Users\Asus\Documents\Railways Project\Time Tabling\precisionTimetabling\Data\Time Tabling CRIS\01_May_2025\Blocksctn_Line.csv')



        #obj.cross_route_filtering(r'C:\Users\Asus\Documents\Railways Project\Time Tabling\CP model\Train_Schedule_Visualisation_4.csv',
                            #r'C:\Users\Asus\Documents\Railways Project\Time Tabling\precisionTimetabling\Data\Time Tabling CRIS\01_May_2025\Train_Schedule.csv',
                            #0.05)'''
        #print("Cross Route Trains:", len(obj.cross_route_trains), obj.cross_route_trains)
        #pd.DataFrame(obj.cross_route_trains,columns=['Train ID']).to_excel("Lateral_Trains.xlsx")
        
        obj.add_decision_variable()
        #print("Total Trains", obj.trains)


        #r'C:\Users\Asus\Documents\Railways Project\Time Tabling\precisionTimetabling\Data\Time Tabling CRIS\01_May_2025\Station_Line.csv',obj.cross_route_trains)
        #print("Total Trains", obj.trains)
        total_trains=[train for train in obj.trains]

        obj.add_constraints()
        #obj.resource_blocking(r"C:\Users\Asus\Documents\Railways Project\Time Tabling\CP model\Train_Schedule_Extra.csv",
                            #r"C:\Users\Asus\Documents\Railways Project\Time Tabling\precisionTimetabling\Data\Time Tabling CRIS\01_May_2025\Station_Line.csv")
        obj.trains=total_trains
        
    

        print()
        print("Count of Blocked Trains",len(blocked_trains))
        print("Count of Trains not yet scheduled", len(all_trains) )
        print("Current batch size", len(batches[batch_pos]))
        print()
        model=obj.model
        batches[batch_pos]=[str(train_no)+"_"+str(day_no) for (train_no, day_no) in batches[batch_pos]]

        model._entry_vars = {
            (train, loc): var
            for train in list(obj.Entry_Timings.keys())
            for loc, var in obj.Entry_Timings[train].items()
            if (train in blocked_trains or train in batches[batch_pos])
        }
        print("Checking_1", set(obj.Entry_Timings.keys()))
        print("Cheking 2", batches[batch_pos])
        #print("Checking_2", obj.Entry_Timings.items())

        model._connection_vars = {
            (train, node_pair,key): var
            for train in obj.Choice_Connection
            for node_pair in obj.Choice_Connection[train]
            for key,var in obj.Choice_Connection[train][node_pair].items()
            if (train in blocked_trains or train in batches[batch_pos])    }

        model._exit_vars= {
            (train, loc): var
            for train in obj.Exit_Timings.keys()
            for loc, var in obj.Exit_Timings[train].items()
            if (train in blocked_trains or train in batches[batch_pos])
        }

        # Objective
        obj.model.Minimize(sum(
        obj.Entry_Timings[f"{train}_{day}"][list(obj.Entry_Timings[f"{train}_{day}"].keys())[-1]]
        - obj.Entry_Timings[f"{train}_{day}"][list(obj.Entry_Timings[f"{train}_{day}"].keys())[0]]
        for train, day in obj.trains))

        
        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = 18000
        solver.parameters.num_search_workers = 1
        solver.parameters.relative_gap_limit = 0.01
        solver.parameters.log_search_progress = True        
        
        status = solver.Solve(obj.model)

        if status == cp_model.OPTIMAL or status == cp_model.FEASIBLE:

            blocked_variables['Connection_Choice']=model._connection_vars
            blocked_variables['Entry_Timings']=model._entry_vars
            blocked_variables['Exit_Timings']=model._exit_vars

            blocked_variables['Connection_Choice'] = {
                 key: solver.Value(var)
                 for key, var in model._connection_vars.items()}

            blocked_variables['Entry_Timings'] = {
            key: solver.Value(var)
            for key, var in model._entry_vars.items()
            }

            blocked_variables['Exit_Timings'] = {
               key: solver.Value(var)
               for key, var in model._exit_vars.items()
            }

            blocked_variables['Trains']=list(set([key[0] for key in model._entry_vars.keys() if (key[0] in batches[batch_pos] or key[0] in blocked_trains) ]))

            blocked_trains=blocked_variables['Trains']
            all_trains=[train_temp for train_temp in all_trains if train_temp not in blocked_trains]

            print("Solution is optimal and length of blocked trains is ", len(blocked_variables['Trains']))
            temp=[]

        else:
            print("No optimal soln.")
            overlapping_trains=[]
            overlap_frequency={}
            for pair in obj.overlapping_train_pairs:
                train1_temp, train2_temp = pair 

                if train1_temp in overlap_frequency.keys():
                            overlap_frequency[train1_temp]=overlap_frequency[train1_temp]+1
                elif train1_temp in blocked_trains:
                            overlap_frequency[train1_temp]=1
                
                if train2_temp in overlap_frequency.keys():
                                overlap_frequency[train2_temp]=overlap_frequency[train2_temp]+1
                elif train2_temp in blocked_trains:
                                overlap_frequency[train2_temp]=1
                

                if train1_temp in blocked_trains:
                    if train2_temp in blocked_trains:
                        continue
                    else:
                        overlapping_trains.append(train1_temp)
                        
                else:
                    if train2_temp in blocked_trains:
                        overlapping_trains.append(train2_temp)
                        


            overlap_frequency = dict(sorted(overlap_frequency.items(), key=lambda x: x[1], reverse=True))

            

            unsolved_trains=[]
            freq_overlapping_trains=list(overlap_frequency.keys())
            freq_overlapping_trains=freq_overlapping_trains[0:max(min(len(freq_overlapping_trains),len(blocked_trains)//4),len(freq_overlapping_trains)//3)]

            if(len(freq_overlapping_trains)<10):
                dict_temp={}
                for train_temp in blocked_trains:
                    dict_temp[train_temp]=len(obj.blocks[train_temp])
                dict_temp = dict(sorted(dict_temp.items(), key=lambda x: x[1], reverse=True))
                freq_overlapping_trains=list(dict_temp.keys())[0:len(blocked_trains)//4]
            print("Trains to be released",freq_overlapping_trains)


            for key in list(blocked_variables['Connection_Choice'].keys()):
                train, node_pair,choice=key
                if train in freq_overlapping_trains or train in  batches[batch_pos]:
                    del blocked_variables['Connection_Choice'][(train,node_pair,choice)]
                    continue
                try:
                    v=blocked_variables['Connection_Choice'][key]
                except:
                    unsolved_trains.append(train)


            for key in list(blocked_variables['Entry_Timings'].keys()):
                train, loc=key
                if train in freq_overlapping_trains or train in  batches[batch_pos]:
                    del blocked_variables['Entry_Timings'][(train,loc)]
                    continue
                try:
                    v=blocked_variables['Entry_Timings'][key]
                except:
                    unsolved_trains.append(train)

            for key in list(blocked_variables['Exit_Timings'].keys()):
                train, loc=key
                if train in freq_overlapping_trains or train in batches[batch_pos]:
                    del blocked_variables['Exit_Timings'][(train,loc)]
                    if train in blocked_variables['Trains']:
                        blocked_variables['Trains'].remove(train)
                    continue
                try:
                    v=blocked_variables['Exit_Timings'][key]
                except:
                    unsolved_trains.append(train)

            unsolved_trains=set(unsolved_trains)
            
            blocked_trains=blocked_variables['Trains']
            all_trains=[]


            for batch in batches:
                for train_temp in batch:
                    if train_temp not in blocked_trains:
                        all_trains.append(train_temp)
            
            
        
            for iter_temp in range(len(batches)):
                batches[iter_temp]=[train_temp for train_temp in batches[iter_temp] if train_temp not in freq_overlapping_trains]

            for train_temp in freq_overlapping_trains:
                    batches[batch_pos].append(train_temp)
        
            index_empty_batches=[]
            for iter_temp in range(len(batches)):
                if(len(batches[iter_temp])==0):
                    index_empty_batches.append(iter_temp)
            for iter_temp in index_empty_batches:
                del batches[iter_temp]


            print("Length of blocked trains", len(blocked_variables['Trains']))
            
            print(len(batches))
            print()
            print("Batch Sizes")
            for batch_pos_2 in range(len(batches)):
                print(len(batches[batch_pos_2]))
            print()
            num_batches=len(batches)
            batch_pos-=len(index_empty_batches)
            print("Number of batches", num_batches)
            print("Current Iteration of batch",batch_pos)
            continue


        for a,b in zip(model._entry_vars.keys(), model._entry_vars.values()):
            Entry_Timings[a]=b
            if(a[0] not in temp):
                temp.append(a[0])

        for a,b in zip(model._exit_vars.keys(), model._exit_vars.values()):
            Exit_Timings[a]=b

        for a,b in zip(model._connection_vars.keys(), model._connection_vars.values()):
            Connection_Choice[a]=b
        
        if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
           print("Objective:", solver.ObjectiveValue())
        else:
           print("Model not optimal")

        num_trains=len(obj.trains)

        if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            for j in range(num_trains):
                    train,day=obj.trains[j]
                    train_name=str(train)+"_"+str(day)
                    for comb in obj.Choice_Connection[train_name].keys():
                        values= [solver.Value(val) for key,val in obj.Choice_Connection[train_name][comb].items()]
                        
            output_mip=pd.DataFrame(columns=['Train', 'Prev_Block', 'Prev_Block_Line', 'Station','Station_Line','Next_Block', 'Next_Block_Line','Entry_Time', 'Exit_Time'])

            stations=obj.Stations
            #print(Stations)
            #print("Total Trains", obj.trains)
            for train,day in obj.trains:
                train=int(train)
                train_name=str(train)+"_"+str(day)  
                prev_block="Not_Defined"
                Connection_prev="Not_Defined"
                i=0
                #print(stations[train], print(blocks[train]))
                for station, block in zip(stations[train][:-1], obj.blocks[train]):
                    Entry_Time_Station=solver.Value(obj.Entry_Timings[train_name][station])
                    Exit_Time_Station=solver.Value(obj.Exit_Timings[train_name][station])
                    Entry_Time_Block= solver.Value(obj.Entry_Timings[train_name][block])
                    Exit_Time_Block=solver.Value(obj.Exit_Timings[train_name][block])
                    Next_Block= block
                    if(i==0):
                        i+=1
                    if(prev_block!="Not_Defined"):
                        try:
                            Connection_prev=obj.valid_connections[(prev_block, station)][[solver.Value(val) for key,val in obj.Choice_Connection[train_name][(prev_block, station)].items()].index(1)]
                        except:
                            print(train, station, block)  
                    Connection=obj.valid_connections[(station,block)][[solver.Value(val) for key,val in obj.Choice_Connection[train_name][(station,block)].items()].index(1)]
                        
                    station_line=Connection[0]
                    block_line=Connection[1]
                    if(Connection_prev=="Not_Defined"):
                            prev_block_line="Not_Defined"
                    else:
                        prev_block_line=Connection_prev[0]
                    output_mip.loc[len(output_mip)]=[train_name, prev_block, prev_block_line, station, station_line, Next_Block,block_line, Entry_Time_Station, Exit_Time_Station ]
                    prev_block=block
                #print()
                Entry_Time_Station=solver.Value(obj.Entry_Timings[train_name][stations[train][-1]])
                Exit_Time_Station=solver.Value(obj.Exit_Timings[train_name][stations[train][-1]])
                if (prev_block!="Not_Defined"):
                    station=stations[train][-1]
                    Connection_prev=obj.valid_connections[(prev_block, station)][[solver.Value(val) for key,val in obj.Choice_Connection[train_name][(prev_block, station)].items()].index(1)]
                    prev_block_line=Connection_prev[0]
                    station_line=Connection_prev[1]
                    output_mip.loc[len(output_mip)]=[train_name, prev_block, prev_block_line, station, station_line, "","", Entry_Time_Station, Exit_Time_Station ]

            output_mip.to_excel("MIP_Intermediate_Output_latest.xlsx", index=False)
            #print("abc")

        else:
            print("No optimal solution found.")
        batch_pos+=1
    


    num_trains=len(obj.trains)
    if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            #print("Connections")
        for i in range(num_trains):
                train,day=obj.trains[i]
                train_name=str(train)+"_"+str(day)
                    
                for comb in obj.Choice_Connection[train_name].keys():
                    values= [solver.Value(val) for key,val in obj.Choice_Connection[train_name][comb].items()]
                    #print(values)
                    #print(valid_connections[comb])
                
                #print()



                


        output_mip=pd.DataFrame(columns=['Train', 'Prev_Block', 'Prev_Block_Line', 'Station','Station_Line','Next_Block', 'Next_Block_Line','Entry_Time', 'Exit_Time'])

        stations=obj.Stations
        #print(Stations)
        #print("Total Trains", obj.trains)
        for train in obj.trains:
            prev_block="Not_Defined"
            Connection_prev="Not_Defined"
            i=0
            train,day=train
            train=int(train)
            train_name=str(train)+"_"+str(day)
                    
            #print(stations[train], print(blocks[train]))
            for station, block in zip(stations[train][:-1], obj.blocks[train]):
                Entry_Time_Station=solver.Value(obj.Entry_Timings[train_name][station])
                Exit_Time_Station=solver.Value(obj.Exit_Timings[train_name][station])
                Entry_Time_Block= solver.Value(obj.Entry_Timings[train_name][block])
                Exit_Time_Block=solver.Value(obj.Exit_Timings[train_name][block])
                Next_Block= block
                if(i==0):
                    #print(train, station, Entry_Time_Station)
                    i+=1
                if(prev_block!="Not_Defined"):
                    try:
                        Connection_prev=obj.valid_connections[(prev_block, station)][[solver.Value(val) for key,val in obj.Choice_Connection[train_name][(prev_block, station)].items()].index(1)]
                    except:
                        print(train, station, block)  
                        #print(obj.Choice_Connection[train_name][(prev_block, station)].items())          
                Connection=obj.valid_connections[(station,block)][[solver.Value(val) for key,val in obj.Choice_Connection[train_name][(station,block)].items()].index(1)]
                
                station_line=Connection[0]
                block_line=Connection[1]
                if(Connection_prev=="Not_Defined"):
                    prev_block_line="Not_Defined"
                else:
                    prev_block_line=Connection_prev[0]
                output_mip.loc[len(output_mip)]=[train_name, prev_block, prev_block_line, station, station_line, Next_Block,block_line, Entry_Time_Station, Exit_Time_Station ]
                prev_block=block
            #print()
            Entry_Time_Station=solver.Value(obj.Entry_Timings[train_name][stations[train][-1]])
            Exit_Time_Station=solver.Value(obj.Exit_Timings[train_name][stations[train][-1]])
            if (prev_block!="Not_Defined"):
                station=stations[train][-1]
                Connection_prev=obj.valid_connections[(prev_block, station)][[solver.Value(val) for key,val in obj.Choice_Connection[train_name][(prev_block, station)].items()].index(1)]
                prev_block_line=Connection_prev[0]
                station_line=Connection_prev[1]
                output_mip.loc[len(output_mip)]=[train_name, prev_block, prev_block_line, station, station_line, "","", Entry_Time_Station, Exit_Time_Station ]

        output_mip.to_excel("MIP_Output_latest.xlsx")
        #print("abc")

    else:
        print("No optimal solution found.")

