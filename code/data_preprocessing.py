#Importing the libraries
import pandas as pd
import numpy as np
import os
from filtering_trains import Filtering
from config import TEMP_DIR

#Class for preprocessing according to the MIP model's requirements
class Data_Preparation:
    
    def __init__(self, list_of_trains,filepath1, station_lines_filepath, block_lines_filepath, block_section_filepath, train_master_filepath,block_section_line_filepath): 
        
        #Creating Dataframes

        #1. Dataframe for current timetable of trains
        self.df=pd.read_csv(filepath1, low_memory=False).loc[:]

        #2. Dataframe for data on block sections
        self.df_block_sections= pd.read_csv(block_section_filepath, low_memory=False)

        #3. Dataframe for data on features of a train
        self.df_trainmaster=pd.read_csv(train_master_filepath, low_memory=False)
        with open(train_master_filepath, 'r', encoding='utf-8', errors='replace') as file:
            df_train_master = pd.read_csv(file, low_memory=False)
        
        #4. Dataframe containing the information on station lines
        self.df_station_lines=pd.read_csv(station_lines_filepath, low_memory=False)

        #5. Dataframe containing information on block lines
        self.df_block_lines= pd.read_csv(block_lines_filepath, low_memory=False)

        self.df_block_section_line=pd.read_csv(block_section_line_filepath, low_memory=False)

        #List of trains
        self.list_of_trains=self.df['MAVTRAINNUMBER'].unique()
        self.list_of_trains_0=self.list_of_trains #Copy of list of trains
        
        #Calling the filtering function for getting trains which enter the section on Monday
        
        #filtering=Filtering([],r'/home/apurv/timetabling/Time_Tabling/precisionTimetabling/Data/Time Tabling CRIS/01_May_2025/Train_Master.csv',
        #filepath1)

        filtering=Filtering([], train_master_filepath, filepath1)
        
        Entry_time=filtering.Entry_time #List of entry time of trains
        day_Entry_time=filtering.day_Entry_time
        self.list_of_trains=filtering.final_train_list[:] #List of trains returned by the filtering function

        #Creating a dictionary with train_num as key for starting time, route, stopping time at different stations and trave time b/w stations
        self.starting_time={} #Starting time of all the trains
        self.route={} #Route of the train having the stations
        self.stopping_time={} #Stopping time of train at different station
        self.stopping_time_new={} #Stopping time of train at different stations based on passenger time, maintenance time and other necessary halts
        self.travel_time={} #Travel time of train at different block sections
        self.platform_count={} #Platform count for different stations
        self.block_lines={} #Block Lines in different block sections
        self.platform_route={} #Route of stations where train will halt
        self.station_platform_lines={} #Platforms at a station
        self.block_route={} #Route of the train with the blocks
        self.super_block_section={} #Dictionary containing key value pairs of sub block and super block
        self.super_block_dict={} #Dictionary for containint list of sub blocks for a super block key
        self.block_route_sorted={}
        self.block_route_pairs={}
        self.initial_cum_distance={}
        self.cum_distance={}
        self.max_speed={} #Maximum speed of a train in a given block
        self.min_travel_time={}
        self.block_length={} #Length of the block
        self.train_priority={}
        self.traffic_allowance={} #Dictionary of dictionaries with inner dictionary having key as block and time as value. Train is key for outer dic.
        self.engg_allowance={} #Dictionary of dictionaries with inner dictionary having key as block and time as value. Train is key for outer dic.
        self.traffic_allowance={} #Dictionary of dictionaries with inner dictionary having key as block and time as value. Train is key for outer dic.
        self.constraint_allowance={} #Dictionary of dictionaries with inner dictionary having key as block and time as value. Train is key for outer dic.
        self.day_movement={} #Dictionary with train as the key and list of binary variables indicating if train operates on that day of the week
        self.valid_lines={}

        #Assigning values to data objects for each train
        self.list_of_trains=list(set([train for (train,day) in self.list_of_trains]))
        count=1      
        #print("Count 11") #Counter  
        print("No. of trains in preproc (independent of slicing)", len(self.list_of_trains))
        print(self.list_of_trains[:10])
        print("List of trains in model",len(list_of_trains))
        print(list_of_trains[:10])
        list_final=[]
        for train in list_of_trains:
            train,_=train
            if train in self.list_of_trains:
                list_final.append(train)
        self.list_of_trains=list_final
        print("No. of trains in preproc (independent of slicing)", len(self.list_of_trains))
        #print("Trains under considerations", self.list_of_trains)
        count=0
        for train in self.list_of_trains:
            #print(train)
            print("Count",count)
            
            count+=1

            #Assigning priority to the trains based on category:
            
            self.train_priority[train]=self.df_trainmaster[self.df_trainmaster['MAVTRAINNUMBER']==str(train)]['MAVTRAINTYPE'].to_list()[0]
            #Finding the cumulative distance for all station on the route
            self.initial_cum_distance[train]=self.df[self.df['MAVTRAINNUMBER']==(train)]['MANCUMDISTANCE'].to_list()[0]
            self.cum_distance[train]=self.df[self.df['MAVTRAINNUMBER']==train]['MANCUMDISTANCE'].to_list()
            self.cum_distance[train]=[round(dist-self.initial_cum_distance[train],2) for dist in self.cum_distance[train]]
            
            self.day_movement[train]=[]
                       

            days=(self.df_trainmaster[self.df_trainmaster['MAVTRAINNUMBER']==str(train)]['MAVDAYSOFSRVC'].to_list()[0]) #Check for days of week on which the train starts from train master
            days=days.split(",")
            for i in range(7):
                    if(int(days[i])==1):
                        self.day_movement[train].append(1)
                    else:
                        self.day_movement[train].append(0)
                        
                
            
            #Slicing the dataset for info relevant to current train
            df2=self.df[self.df['MAVTRAINNUMBER']==train] 
            self.route[train]= df2['MAVSTTNCODE'].to_list() #List of stations on the train's route 
            print("Stations inside Prepoc", train, len(self.route[train]))
            self.block_route[train]=self.df[self.df['MAVTRAINNUMBER']==train]['MAVBLCKSCTN'].unique()[:-1] #List of Blocks sections through which the train passes
            self.block_route_sorted[train]=list(map(lambda block:'-'.join(sorted(block.split('-'))), self.block_route[train])) #List of Block sections lexigographically sorted
            self.block_route_pairs[train]=((a,b) for a,b in zip(self.block_route[train][:-1], self.block_route_sorted[train])) #List containing pairs of (station,block)
            
            #Starting time of the train
            self.starting_time[train]=day_Entry_time[train]
            self.stopping_time[train]={i:j for i, j in zip(self.route[train] , (df2['MANWTTDPRT']-df2['MANWTTARVL']).values)} #List for stopping time of trains at different stations
            self.stopping_time_new[train]={i:j for i,j in zip(self.route[train], df2['MANCSTPGTIME'].values)} #New stopping time 
            reversal_list=df2['MACRVSLSTTN'].to_list()	
            crew_change_list=df2['MACCREWCHNG'].to_list()
            loco_change_list=df2['MACLOCOCHANGE'].to_list()
            for station,i,j,k in zip(list(self.stopping_time_new[train].keys()),reversal_list, crew_change_list, loco_change_list):
                 if(i=='Y'):
                     self.stopping_time_new[train][station]=max(self.stopping_time_new[train][station], 300)
                 if(j=='Y'):
                     self.stopping_time_new[train][station]=max(self.stopping_time_new[train][station], 600)
                 if(k=='Y'):
                     self.stopping_time_new[train][station]=max(self.stopping_time_new[train][station], 1200)
                
            

            self.travel_time[train]={i:j for i, j in zip(self.block_route[train],(df2['MANWTTNEXTARVL'] -df2['MANWTTDPRT']).values )}#List for travel time of blocks according to original
            
            #Data on minimum travel time
            self.max_speed[train]={}
            self.min_travel_time[train]={}
            missing_blocks_length=[]
            self.traffic_allowance[train]={}
            self.engg_allowance[train]={}
            self.constraint_allowance[train]={}
            for block in self.block_route[train]:
                try:
                    #Length of the block
                    #self.traffic_allowance[train][block]= self.df[self.df['MAVBLCKSCTN']==block]['MANTRFCALWC'].to_list()[0]
                    #self.engg_allowance[train][block]= self.df[self.df['MAVBLCKSCTN']==block]['MANENGGALWC'].to_list()[0]
                    #self.constraint_allowance[train][block]= self.df[self.df['MAVBLCKSCTN']==block]['MANCONSTRAINTTIME'].to_list()[0]
                    #self.block_length["-".join(block.split("-")[::-1])]=self.df_block_section_line[self.df_block_section_line['MAVBLCKSCTN']==block]['MANLINELENGTH'].to_list()[0]
                    self.block_length[block]=self.df_block_sections[self.df_block_sections['MAVBLCKSCTN']==block]['MANINTRDIST'].to_list()[0]

                except:
                    try:
                        self.block_length[block]=self.df_block_section_line[self.df_block_section_line['MAVBLCKSCTN']==block]['MANLINELENGTH'].to_list()[0]
                    except Exception as e :
                        self.block_length[block]=0
                        #print(e)
                        #print("Missing",block)
                        missing_blocks_length.append(block)
                    
                #Setting travel time same as that in orignal block
                #self.min_travel_time[train][block]=self.travel_time[train][block]
                #Updating the minimum travel time to BRT
                self.min_travel_time[train][block]=self.df[(self.df['MAVTRAINNUMBER']==train) & (self.df['MAVBLCKSCTN']==block)]['MANRUNTIME'].to_list()[0]
                
            #Assigning super blocks to the sub blocks 
            for i in range(len(self.block_route[train])):
                sub_block=self.block_route[train][i]
                if(pd.isna(sub_block)):
                    continue
                if sub_block not in self.super_block_section.keys():
                    self.super_block_section[sub_block]=df2[df2['MAVBLCKSCTN']==sub_block]['MAVCOABLCKSCTN'].values[0]
                
            #List of platfoms where train will stop
            self.platform_route[train] = df2[df2['MANCSTPGTIME']>0]['MAVSTTNCODE'].to_list() 
            self.platform_route[train]=df2[df2['MANWTTARVL']!=df2['MANWTTDPRT']]['MAVSTTNCODE'].to_list()
            
        
        #Series with key as super blocks and count of subblocks as the value
        self.super_blocks=pd.Series(list(self.super_block_section.values())).value_counts()
        #List of super blocks with more than one sub block
        self.super_blocks=list(self.super_blocks[self.super_blocks>1].keys())
        self.super_blocks_dict={} #Dictionary with superblocks as keys and list of sub blocks as values
        for block in self.super_blocks:
            #Dictionary with superblocks as key and list of sub blocks as value
            self.super_blocks_dict[block]=list(self.df[self.df['MAVCOABLCKSCTN']==block]['MAVBLCKSCTN'].unique())
            self.super_blocks_dict[block]=[blck for blck in self.super_blocks_dict[block] if blck==blck]       
        
        #3. Dataframe containing the information on station lines
        self.df_station_lines=pd.read_csv(station_lines_filepath, low_memory=False)
        #4. Dataframe containing information on block lines
        self.df_block_lines= pd.read_csv(block_lines_filepath, low_memory=False)
        #5. Datframe containing information on valid block_lines and station_lines pair
        self.df_block_sections= pd.read_csv(block_section_filepath, low_memory=False)

        #Dictionary for valid station line and block line connections
        self.valid={}
        #Dataframe for connections
        df_connections=pd.DataFrame(columns=['Station', 'Block', 'Connections'])

        #Assigning count of block lines and stations lines to respective block sections and stations
        count=0
        for train in self.list_of_trains:
            #Assigning count of block lines to respective block sections based on the super block
            print(count)
            count+=1
            for i in range(len(self.block_route[train])):
                block_sec= self.block_route[train][i]
                if(pd.isna(block_sec)):
                    continue
                #Assinging the count of lines to a block section
                if block_sec not in self.block_lines.keys():
                    try:
                        #self.block_lines[block_sec]=len(self.df_block_lines[self.df_block_lines['MAVBLCKSCTN']==self.super_block_section[block_sec]]['MANBSLINENUMB'].unique())
                        self.block_lines[block_sec]=self.df_block_sections[self.df_block_sections['MAVBLCKSCTN']==self.super_block_section[block_sec]]['MANNUMBLINES'].to_list()[0]
                        self.block_lines['-'.join(sorted(block_sec.split('-')))]=self.block_lines[block_sec]
                        self.block_lines[self.super_block_section[block_sec]]=self.block_lines[block_sec]
                    except:
                        #print("Super block module",block_sec, self.super_block_section[block_sec])
                        missing_blocks_length.append(block_sec)
                if block_sec not in self.valid_lines.keys():
                        #print(block_sec)
                        #print(self.super_block_section[block_sec])
                        #print()
                        self.valid_lines[block_sec]=self.df_block_sections[self.df_block_sections['MAVBLCKSCTN']==self.super_block_section[block_sec]]['MANNUMBLINES'].to_list()[0]
                        self.valid_lines[block_sec]=[line+1 for line in range(int(self.valid_lines[block_sec]))]
            #Assigning count of station lines to respective stations
            for station in self.route[train]:
                if station not in self.platform_count.keys():
                    self.platform_count[station]=self.df_station_lines[self.df_station_lines['MAVSTTNCODE']==station]['MAVLINENUMB'].nunique()
                    self.station_platform_lines[station]=self.df_station_lines[(self.df_station_lines['MAVSTTNCODE']==station) & (self.df_station_lines['MACPLATFORM']=='Y')]['MANSEQNUMB'].tolist()
                if station not in self.valid_lines.keys():
                    self.valid_lines[station]=self.df_station_lines[self.df_station_lines['MAVSTTNCODE']==station]['MAVLINENUMB'].nunique()
                    self.valid_lines[station]=[line+1 for line in range(int(self.valid_lines[station]))]

            #Assigning valid staion-block connections
            prev_block="-1"
            #Making a list of staions and consecutive block section as pairs
            route= list(zip(self.route[train][:-1], self.block_route[train])) 
            for i in range(len(route)):      
                    #Initialising the key of that particluar (staion, block) or (block, station) pair
                    if(route[i][0] not in self.valid.keys()):
                            self.valid[route[i][0]]={}
                    
                    #Getting the super block section for that particular block
                    super_block=self.super_block_section[route[i][1]]
                    
                    #If the block itself is a super block
                    if(super_block==route[i][1]):
                        
                        #Filtering connections for that station block pair
                        df3=self.df_block_lines[(self.df_block_lines['MAVSTTNCODE']==super_block.split('-')[0]) & (self.df_block_lines['MAVBLCKSCTN']==super_block)]                  
                        
                        #Assigning the value to the key
                        if(route[i][1] not in self.valid[route[i][0]].keys()):
                          self.valid[route[i][0]][route[i][1]]=[(int(a), int(b)) for a,b in list(zip(df3['MANSTTNLINENUMB'], df3['MANBSLINENUMB']))]#list(zip(df3['MANSTTNLINENUMB'], df3['MANBSLINENUMB']))

                    #If the block is not a super block
                    else:
                        if(route[i][1] not in self.valid[route[i][0]].keys()):
                         
                         #If the station is the strating station of super bloclk
                         if(route[i][0]==super_block.split('-')[0]):
                             df3=df3=self.df_block_lines[(self.df_block_lines['MAVSTTNCODE']==super_block.split('-')[0]) & (self.df_block_lines['MAVBLCKSCTN']==super_block)]
                             self.valid[route[i][0]][route[i][1]]=[(int(a), int(b)) for a,b in zip(df3['MANSTTNLINENUMB'], df3['MANBSLINENUMB'])]
                         
                         #If the stations is in betwee the super block
                         else:
                            df3=df3=self.df_block_lines[(self.df_block_lines['MAVSTTNCODE']==super_block.split('-')[0]) & (self.df_block_lines['MAVBLCKSCTN']==super_block)]
                            self.valid[route[i][0]][route[i][1]]=list((int(i),int(i)) for i in df3['MANBSLINENUMB'].unique())
                         
                    
                    #For the last station
                    if(self.route[train][-1] not in self.valid.keys()):
                            self.valid[self.route[train][-1]]={}
                    #Getting super block for the last block in the route
                    super_block=self.super_block_section[route[-1][1]]
                    #Connection for last super block and last station
                    df3=df3=self.df_block_lines[(self.df_block_lines['MAVSTTNCODE']==super_block.split('-')[0]) & (self.df_block_lines['MAVBLCKSCTN']==super_block)]
                    self.valid[self.route[train][-1]][route[-1][1]]=[(int(a), int(b)) for a,b in list(zip(df3['MANSTTNLINENUMB'], df3['MANBSLINENUMB']))]
                    df_connections.loc[len(df_connections)]=(route[i][0], route[i][1], self.valid[route[i][0]][route[i][1]])

                    #Connections between previous block and current station  
                    if(prev_block!="-1"):
                        if(prev_block not in self.valid[route[i][0]].keys()):
                            super_block=self.super_block_section[prev_block]

                            #If previous block itself is a super block
                            if(super_block==prev_block):
                                df3=self.df_block_lines[(self.df_block_lines['MAVSTTNCODE']==super_block.split('-')[1]) & (self.df_block_lines['MAVBLCKSCTN']==super_block)]                  
                                if(prev_block not in self.valid[route[i][0]].keys()):
                                    self.valid[route[i][0]][prev_block]=list(zip(df3['MANSTTNLINENUMB'], df3['MANBSLINENUMB']))
                            else:
                                #If current station is end of a super block
                                if(route[i][0]==super_block.split('-')[1]):
                                    df3=df3=self.df_block_lines[(self.df_block_lines['MAVSTTNCODE']==super_block.split('-')[1]) & (self.df_block_lines['MAVBLCKSCTN']==super_block)]
                                    self.valid[route[i][0]][prev_block]=[(int(a), int(b)) for a,b in list(zip(df3['MANSTTNLINENUMB'], df3['MANBSLINENUMB']))]#list(zip(df3['MANSTTNLINENUMB'], df3['MANBSLINENUMB']))
                                #If current station is an intermediate station in a super block
                                else:
                                    df3=df3=self.df_block_lines[(self.df_block_lines['MAVSTTNCODE']==super_block.split('-')[0]) & (self.df_block_lines['MAVBLCKSCTN']==super_block)]
                                    self.valid[route[i][0]][prev_block]=list((int(i),int(i)) for i in df3['MANBSLINENUMB'].unique())
       
                        df_connections.loc[len(df_connections)]=(route[i][0], prev_block, self.valid[route[i][0]][prev_block])
                        
                    prev_block=route[i][1]
        #Optional correction (BTP_FIX_VALID_LINES=1). The no-overlap rule is built only for the lines in valid_lines[node],
        #which the code above fills with 1..N (N = MANNUMBLINES for a block, the number of distinct line numbers for a
        #station). The solver, however, may choose any line that appears in the station-block connection pairs, so a
        #line above N (a block) or outside 1..count (a station numbered 2,3,4) had no no-overlap rule and trains could
        #share it. Add every line that appears in a connection pair for the node; the old list is kept, so nodes whose
        #data is consistent are unchanged.
        if os.environ.get("BTP_FIX_VALID_LINES") == "1":
            extra = {}
            for station, blocks_of in self.valid.items():
                for block, pairs in blocks_of.items():
                    for pair in pairs:
                        try:
                            station_line, block_line = int(pair[0]), int(pair[1])
                        except (TypeError, ValueError):
                            continue
                        extra.setdefault(station, set()).add(station_line)
                        extra.setdefault(block, set()).add(block_line)
            widened = 0
            for node, lines in extra.items():
                if node in self.valid_lines:
                    merged = sorted(set(self.valid_lines[node]) | lines)
                    if merged != list(self.valid_lines[node]):
                        widened += 1
                        self.valid_lines[node] = merged
            print(f"BTP_FIX_VALID_LINES: no-overlap lines widened at {widened} nodes", flush=True)
        #pd.DataFrame(missing_blocks_length, columns=["Missing Blocks"]).to_csv("Missing_Blocks.csv")
        os.makedirs(TEMP_DIR, exist_ok=True)
        df_connections.to_csv(os.path.join(TEMP_DIR, "Connections.csv"))
       
    def data_printing(self):
            block_data_df=pd.DataFrame(columns=['train','block_sec','block_sec_sorted','super_block_sec','block_sec_lines'])
            for train in self.list_of_trains:
                #print(train)
                blocks_data=[(train,blck[0], blck[1], self.super_block_section[blck[1]], self.block_lines[blck[1]]) for blck in (zip(self.block_route[train], self.block_route_sorted[train]))]
                for data in blocks_data:
                    block_data_df.loc[len(block_data_df)]=data          
            block_data_df.to_excel('block_data.xlsx')   
        
                   



      
    

              
