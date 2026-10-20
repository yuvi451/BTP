from gurobipy import Model, GRB
import pandas as pd
import numpy as np
from filtering_trains import Filtering
from incremental_heuristic_decomposition_CP_SAT_latest import MIP_Heuristic
from ortools.sat.python import cp_model
import sys


def main():
    #filtering=Filtering([],r'/home/apurv/timetabling/Time_Tabling/precisionTimetabling/Data/Time Tabling CRIS/01_May_2025/Train_Master.csv',
                     #r'/home/apurv/timetabling/Time_Tabling/CP_model/Train_Schedule_Visualisation_4.csv')'''
    
    filtering=Filtering([],r'C:\Users\Asus\Documents\Railways Project\Time Tabling\Server_Outputs\timetabling\Time_Tabling\precisionTimetabling\Data\Time Tabling CRIS\01_May_2025\Train_Master.csv',
                     r'C:\Users\Asus\Documents\Railways Project\Time Tabling\Server_Outputs\timetabling\Time_Tabling\CP_model\Train_Schedule_Visualisation_4.csv')

    
    #df_train_schedule=pd.read_csv(r'/home/apurv/timetabling/Time_Tabling/CP_model/Train_Schedule_Visualisation_4.csv',low_memory=False)
    #df_station_line = pd.read_csv(r'/home/apurv/timetabling/Time_Tabling/precisionTimetabling/Data/Time Tabling CRIS/01_May_2025/Station_Line.csv',low_memory=False)

    df_train_schedule=pd.read_csv(r'C:\Users\Asus\Documents\Railways Project\Time Tabling\Server_Outputs\timetabling\Time_Tabling\CP_model\Train_Schedule_Visualisation_4.csv',low_memory=False)
    df_station_line = pd.read_csv(r'C:\Users\Asus\Documents\Railways Project\Time Tabling\Server_Outputs\timetabling\Time_Tabling\precisionTimetabling\Data\Time Tabling CRIS\01_May_2025\Station_Line.csv',low_memory=False)
        
    list_of_trains=filtering.final_train_list[:] 
    #print("List of trains" ,list_of_trains[11:20])
    #print("Count of trains", len(list_of_trains))

    #terminal_end_points=[ 'DAE', 'WR', 'R', 'WRC'] #AJNI NGP KAV IB JSG JSRY
    #terminal_end_points=['AJNI','NGP', 
    border_blocks=['AJNI-NGP', 'IB-JSG', 'NGP-AJNI', 'JSG-IB']


    routes=['HWH-ROB', 'IB-WR', 'NGP-CSMT']
    routes=['HWH-SUA', 'TATA-DURG', 'MDH-BSL', 'GAO-CSMT']
    routes=['HWH-SMCK', 'MCA-RHE', 'GOL-CPH', 'KDTR-DURG','URK-BTBR','BRD-BDWD','PS-IGP','KBSN-CSMT']
    routes=['HWH-CSMT', 'BSBP-TATA', 'MCA-RHE', 'GOL-CPH', 'KDTR-DURG','URK-BTBR','BRD-BDWD','PS-IGP','KBSN-CSMT']
    route_activated=[[False, False] for i in range(len(routes))]
    route_12261=df_train_schedule[df_train_schedule['MAVTRAINNUMBER']==12261]['MAVSTTNCODE'].to_list()
    route_12262=df_train_schedule[df_train_schedule['MAVTRAINNUMBER']==12262]['MAVSTTNCODE'].to_list()
    route_stations={}


    for route in routes:
        route_stations[route]=[]
        

    for st in route_12261:
        for ind,route in enumerate(routes):
            if(route.split("-")[0]==st):
                route_activated[ind][0]= True
            if(route.split("-")[1]==st):
                route_activated[ind][1]= True
            #print(st, route, ind, route_activated[ind])
            if(route_activated[ind][0]==True and route_activated[ind][1]==False):
                #print(st, route_activated[ind], route)
                route_stations[route].append(st)
            if(route_activated[ind][0]==False and route_activated[ind][1]==True):
                #print(st, route_activated[ind], route)
                route_stations[route].append(st)
            if(route_activated[ind][0]==True and route_activated[ind][1]==True):
                #print(st, route_activated[ind], route)
                route_stations[route].append(st)
                route_activated[ind][0]= False
                route_activated[ind][1]= False


    route_activated=[[False, False] for i in range(len(routes))]

    for st in route_12262:
        for ind,route in enumerate(routes):
            if(route.split("-")[0]==st):
                route_activated[ind][0]= True
            if(route.split("-")[1]==st):
                route_activated[ind][1]= True
            #print(st, route, ind, route_activated[ind])
            if(route_activated[ind][0]==True and route_activated[ind][1]==False):
                #print(st, route_activated[ind], route)
                route_stations[route].append(st)
            if(route_activated[ind][0]==False and route_activated[ind][1]==True):
                #print(st, route_activated[ind], route)
                route_stations[route].append(st)
            if(route_activated[ind][0]==True and route_activated[ind][1]==True):
                #print(st, route_activated[ind], route)
                route_stations[route].append(st)
                route_activated[ind][0]= False
                route_activated[ind][1]= False

    for key in route_stations.keys():
        route_stations[key]=list(set(route_stations[key]))
        #print(key, (route_stations[key]))
        print()

    prev_key=""
    for ind, key in enumerate(route_stations.keys()):
        route_stations[key]=list(set(route_stations[key]))
        if(ind>0):
            seq_route_stations= df_train_schedule[(df_train_schedule['MAVTRAINNUMBER']==12262)]['MAVSTTNCODE'].unique()
            common_stations=[st for st in list(set(route_stations[key])) if st in list(set(route_stations[prev_key]))]
            seq_route_stations=[st for st in seq_route_stations if st in seq_route_stations if st in common_stations][0:1]
            print(seq_route_stations)
            print(route_stations[key])
            print(common_stations)

        prev_key = key
        if(ind==1):
         sys.exit()

        df_train_schedule_temp=df_train_schedule[df_train_schedule['MAVSTTNCODE'].isin(route_stations[key])]
        
        start_station=key.split("-")[0]
                
        df_train_schedule_temp.to_csv(f"train_schedule_temp_{ind}.csv")
        #train_schedule_path= rf'/home/apurv/timetabling/Time_Tabling/CP_model/train_schedule_temp_{ind}.csv'
        train_schedule_path=rf'\Users\Asus\Documents\Railways Project\Time Tabling\Server_Outputs\timetabling\Time_Tabling\CP_model\train_schedule_temp_{ind}.csv'
        flex_window=600+1200*(ind)
        if(ind>0):
            obj=timetabling(train_schedule_path,start_station,common_stations,flex_window,obj)
        else:
            obj=timetabling(train_schedule_path,"98765",[])
        


def timetabling(train_schedule_path,start_station, common_stations, flex_window=600, obj_1=None):
    
    #filtering=Filtering([],r'/home/apurv/timetabling/Time_Tabling/precisionTimetabling/Data/Time Tabling CRIS/01_May_2025/Train_Master.csv',
                            #train_schedule_path)


    filtering=Filtering([],r'C:\Users\Asus\Documents\Railways Project\Time Tabling\Server_Outputs\timetabling\Time_Tabling\precisionTimetabling\Data\Time Tabling CRIS\01_May_2025\Train_Master.csv',
                                train_schedule_path)
        
    list_of_trains=filtering.final_train_list
        
    dict_train_days={}
    for d in range(7):
         dict_train_days[d]=[]
    for train in list_of_trains:
             day=int(train[1])
             dict_train_days[day].append(train)

    
    for d in range(0,4,7):
        temp_list_trains=[]
        for train in dict_train_days[d]:
           temp_list_trains.append(train[0])
        for train in dict_train_days[d+1]:
           temp_list_trains.append(train[0])
        for train in dict_train_days[d+2]:
           temp_list_trains.append(train[0])
        for train in dict_train_days[d+3]:
           temp_list_trains.append(train[0])
        for train in filtering.daywise_train_list[d+4]:
           temp_list_trains.append(train[0])
        for train in filtering.daywise_train_list[d+5]:
           temp_list_trains.append(train[0])
        for train in filtering.daywise_train_list[d+6]:
           temp_list_trains.append(train[0])
 
        train_schedule_temp = pd.read_csv(train_schedule_path)
        train_schedule_temp=train_schedule_temp[train_schedule_temp['MAVTRAINNUMBER'].isin(temp_list_trains)]
        train_schedule_temp.to_csv(f"train_schedule_temp_day_{d}.csv")
    
    obj_final=None
    obj_2=None    

    for d in range(0,4,7):
        filtering=Filtering([],r'C:\Users\Asus\Documents\Railways Project\Time Tabling\Server_Outputs\timetabling\Time_Tabling\precisionTimetabling\Data\Time Tabling CRIS\01_May_2025\Train_Master.csv',
                            train_schedule_path)
        list_of_trains=filtering.final_train_list
        print("Total count of trains",len(list_of_trains))
        temp_list_trains=[]
        for train in filtering.daywise_train_list[d]:
           temp_list_trains.append((train[0],0))
        for train in filtering.daywise_train_list[d+1]:
           temp_list_trains.append((train[0],0))
        for train in filtering.daywise_train_list[d+2]:
           temp_list_trains.append((train[0],0))
        for train in filtering.daywise_train_list[d+3]:
           temp_list_trains.append((train[0],0))
        for train in filtering.daywise_train_list[d+4]:
           temp_list_trains.append((train[0],0))
        for train in filtering.daywise_train_list[d+5]:
           temp_list_trains.append((train[0],0))
        for train in filtering.daywise_train_list[d+6]:
           temp_list_trains.append((train[0],0))
 
        filtering.final_train_list=[train for train in filtering.final_train_list if train in temp_list_trains]
        filtering.final_train_list=list(set(temp_list_trains))
        filtering.final_train_list= filtering.final_train_list[:]
        print(filtering.final_train_list[0:5])
        print("Count of trains after slicing",len(filtering.final_train_list))
        print("Value of d",d)
        filtering.final_train_list=filtering.final_train_list[0:700] #+  filtering.final_train_list[-200:]
        if(d>0):
          for train in obj_2.Entry_Timings.keys():
            if(solver.Value(list(obj_2.Entry_Timings[train].values())[0])<86400*(d) and solver.Value(list(obj_2.Entry_Timings[train].values())[-1])>=86400*(d)):
               if train not in filtering.final_train_list:
                     filtering.final_train_list.append((int(train.split("_")[0]), int(train.split("_")[1])))
        
        obj_2, solver=scheduling(filtering,train_schedule_path,start_station,common_stations,flex_window,obj_1,d,obj_2)

        if(obj_final==None):
           obj_final={}
           obj_final['Entry_Timings']={}
           obj_final['Exit_Timings']={}
           obj_final['Line_Assigned']={}

        for train_temp in obj_2.Entry_Timings.keys():
               obj_final['Entry_Timings'][train_temp]= {}
               obj_final['Exit_Timings'][train_temp]= {}
               obj_final['Line_Assigned'][train_temp]= {}

               for node in obj_2.Entry_Timings[train_temp].keys():
                   obj_final['Entry_Timings'][train_temp][node]= solver.Value(obj_2.Entry_Timings[train_temp][node])
               for node in obj_2.Exit_Timings[train_temp].keys():
                   obj_final['Exit_Timings'][train_temp][node]= solver.Value(obj_2.Exit_Timings[train_temp][node])
               for node in obj_2.Line_Assigned[train_temp].keys():
                   obj_final['Line_Assigned'][train_temp][node]= solver.Value(obj_2.Line_Assigned[train_temp][node])
               
        print("Count of train in obj_final", len(list(obj_final['Entry_Timings'].keys())))
        print("Count of train in obj_2", len(list(obj_2.Entry_Timings.keys())))
                
       
    return obj_final


def scheduling(filtering, train_schedule_path, start_station, common_stations, flex_window=600, obj_1=None,day_window=0, obj_2=None):
 
    list_of_trains=filtering.final_train_list 
    #print("List of trains",list_of_trains)
    #print(len(list_of_trains))
    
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

    print("Count of trains", len(all_trains))
    #Batching on basis of Train Type
    #df_trainmaster= pd.read_csv(r'/home/apurv/timetabling/Time_Tabling/precisionTimetabling/Data/Time Tabling CRIS/01_May_2025/Train_Master.csv',
                                    #low_memory=False)

    df_trainmaster= pd.read_csv(r'C:\Users\Asus\Documents\Railways Project\Time Tabling\Server_Outputs\timetabling\Time_Tabling\precisionTimetabling\Data\Time Tabling CRIS\01_May_2025\Train_Master.csv',
                                    low_memory=False)
    num_batches=len(batches)

    #List of blocked trains
    blocked_trains=[]

    #Dataframe for storing info on blocked trains
    blocked_trains_timetable=pd.DataFrame(columns=['Train', 'Prev_Block', 'Prev_Block_Line', 'Station','Station_Line','Next_Block', 'Next_Block_Line','Entry_Time', 'Exit_Time'])

    flag_prev_time_table=False
    batch_pos=0

    #print(all_trains)
    while(batch_pos<num_batches):
            if(len(batches[batch_pos])==0):
                continue    
            
            
            flag_prev_time_table=True
            border_blocks=[]
            
            #obj=MIP_Heuristic(all_trains, blocked_trains,blocked_variables,batches[batch_pos],blocked_trains_timetable,train_schedule_path,
                            #r'/home/apurv/timetabling/Time_Tabling/precisionTimetabling/Data/Time Tabling CRIS/01_May_2025/Station_Line.csv',
                    #r'/home/apurv/timetabling/Time_Tabling/precisionTimetabling/Data/Time Tabling CRIS/01_May_2025/Line_Connections_4.csv',
                    #r'/home/apurv/timetabling/Time_Tabling/precisionTimetabling/Data/Time Tabling CRIS/01_May_2025/Blocksctn.csv',
                    #r'/home/apurv/timetabling/Time_Tabling/precisionTimetabling/Data/Time Tabling CRIS/01_May_2025/Train_Master.csv',
                    #r'/home/apurv/timetabling/Time_Tabling/precisionTimetabling/Data/Time Tabling CRIS/01_May_2025/Blocksctn_Line.csv',
                    #obj_1,border_blocks,start_station, flex_window)
            #r'/home/apurv/timetabling/Time_Tabling/precisionTimetabling/Data/Time Tabling CRIS/01_May_2025/Train_Master.csv',
                     #r'/home/apurv/timetabling/Time_Tabling/CP_model/Train_Schedule_Visualisation_4.csv'
            obj=MIP_Heuristic(all_trains, blocked_trains,blocked_variables,batches[batch_pos],blocked_trains_timetable,train_schedule_path,
                                r'C:\Users\Asus\Documents\Railways Project\Time Tabling\Server_Outputs\timetabling\Time_Tabling\precisionTimetabling\Data\Time Tabling CRIS\01_May_2025\Station_Line.csv',
                                r'C:\Users\Asus\Documents\Railways Project\Time Tabling\Server_Outputs\timetabling\Time_Tabling\precisionTimetabling\Data\Time Tabling CRIS\01_May_2025\Line_Connections_4.csv',
                                r'C:\Users\Asus\Documents\Railways Project\Time Tabling\Server_Outputs\timetabling\Time_Tabling\precisionTimetabling\Data\Time Tabling CRIS\01_May_2025\Blocksctn.csv',
                                r'C:\Users\Asus\Documents\Railways Project\Time Tabling\Server_Outputs\timetabling\Time_Tabling\precisionTimetabling\Data\Time Tabling CRIS\01_May_2025\Train_Master.csv',
                                r'C:\Users\Asus\Documents\Railways Project\Time Tabling\Server_Outputs\timetabling\Time_Tabling\precisionTimetabling\Data\Time Tabling CRIS\01_May_2025\Blocksctn_Line.csv',
                                obj_1,border_blocks,start_station, flex_window)
            
            obj.add_decision_variable()
            obj.add_constraints()


            #obj.fixing_variables(r'C:\Users\Asus\Documents\Railways Project\Time Tabling\CP model\Train_Schedule_Visualisation_4.csv',
            #r'C:\Users\Asus\Documents\Railways Project\Time Tabling\precisionTimetabling\Data\Time Tabling CRIS\01_May_2025\Station_Line.csv',obj.cross_route_trains)
            #print("Total Trains", obj.trains)
            total_trains=[train for train in obj.trains]

            
            obj.trains=total_trains
            
            #Fixings for train which were also present in previous section
            if (obj_1!=None):
              prev_sec_trains=obj_1['Entry_Timings'].keys()
              current_sec_trains=obj.Entry_Timings.keys()
              #print("Previous Section Trains",prev_sec_trains)
              #print("Current Section Trains", obj.Entry_Timings.keys())
              common_trains=[train for train in prev_sec_trains if train in current_sec_trains]
              for train in common_trains:
                     if (start_station in obj_1['Entry_Timings'][train].keys()):
                          print("Fixing for the train",train, start_station)
                          #print(train, start_station,obj_1['Entry_Timings'][train][start_station], obj_1['Exit_Timings'][train][start_station],int(obj_1['Line_Assigned'][train][start_station]))
                          #print("Halt Time", obj.halt_time_new[int(train.split("_")[0])][start_station])
                          obj.model.Add(obj.Entry_Timings[train][start_station]==obj_1['Entry_Timings'][train][start_station])
                          obj.model.Add(obj.Exit_Timings[train][start_station]==obj_1['Exit_Timings'][train][start_station])
                          obj.model.Add(obj.Line_Assigned[train][start_station]==int(obj_1['Line_Assigned'][train][start_station]))
            
            #Fixings for train which were present in previous window
            #if (obj_2!=None):
              #prev_window_trains=obj_2.Entry_Timings.keys()
              #current_window_trains=obj.Entry_Timings.keys()
              #print("Current Window Trains", current_window_trains)
              #print("Previous Window Trains", prev_window_trains)
              #common_trains=[train for train in prev_window_trains if train in current_window_trains]
              #print("Common Trains", common_trains)
              #for train in common_trains:
                     #if(solver.Value(list(obj_2.Entry_Timings[train].values())[0])>=86400*(day_window)):
                            #print("Entry time of train", train, list(solver.Value(obj_2.Entry_Timings[train].values())[0]))
                            #continue
                     #print("Fixing for day window",train)
                     #for node in obj_2.Entry_Timings[train].keys():
                          #if node not in common_stations:
                             #continue
                          #if(solver.Value(obj_2.Entry_Timings[train][node])>=86400*(day_window)):
                              #continue
                          #print("Fixing for the train and node",train, node,solver.Value(obj_2.Entry_Timings[train][node]))
                          #print(train, start_station,solver.Value(obj_1.Entry_Timings[train][start_station]), solver.Value(obj_1.Exit_Timings[train][start_station]), solver.Value(int(obj_1.Line_Assigned[train][start_station])))
                          #print("Halt Time", obj.halt_time_new[int(train.split("_")[0])][start_station])
                          #obj.model.Add(obj.Entry_Timings[train][node]==solver.Value(obj_2.Entry_Timings[train][node]))
                          #obj.model.Add(obj.Exit_Timings[train][node]==solver.Value(obj_2.Exit_Timings[train][node]))
                          #obj.model.Add(obj.Line_Assigned[train][node]==solver.Value(int(obj_2.Line_Assigned[train][node])))

            #Fixings for trains which are present for more than one day in a week
            print()
            for t1 in obj.Entry_Timings.keys():
                for t2 in obj.Entry_Timings.keys():
                       tn_1,d_1=t1.split("_")
                       tn_2,d_2=t2.split("_")
                       if (tn_1!=tn_2 or d_1==d_2 or int(d_1)<int(d_2)):
                            continue 
                       #print("Same train",t1,t2)
                       for st in obj.Entry_Timings[t1].keys(): 
                         d_1=int(d_1)
                         d_2=int(d_2) 
                         obj.model.Add(obj.Entry_Timings[t1][st]==obj.Entry_Timings[t2][st]+86400*(d_1-d_2))
                         obj.model.Add(obj.Exit_Timings[t1][st]==obj.Exit_Timings[t2][st]+86400*(d_1-d_2))
                         #obj.model.Add(obj.Line_Assigned[t1][st]==int(obj_1.Line_Assigned[t2][st]))

    
            #Fixings for trains which are present for more than one day in a week
            if (obj_2!=None):
              #print()
              for t1 in obj.Entry_Timings.keys():
                for t2 in obj_2.Entry_Timings.keys():
                       tn_1,d_1=t1.split("_")
                       tn_2,d_2=t2.split("_")
                       if (tn_1!=tn_2 or d_1==d_2):
                            continue 
                       #print("Same train but different windows",t1,t2)
                       for st in obj.Entry_Timings[t1].keys(): 
                         d_1=int(d_1)
                         d_2=int(d_2) 
                         
            model=obj.model
            batches[batch_pos]=[str(train_no)+"_"+str(day_no) for (train_no, day_no) in batches[batch_pos]]

            model._entry_vars = {
                (train, loc): var
                for train in list(obj.Entry_Timings.keys())
                for loc, var in obj.Entry_Timings[train].items()
                if (train in blocked_trains or train in batches[batch_pos])
            }
            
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
            # Objective
            obj.model.Minimize(sum(
            obj.Entry_Timings[f"{train}_{day}"][list(obj.Entry_Timings[f"{train}_{day}"].keys())[-1]]
            - obj.Entry_Timings[f"{train}_{day}"][list(obj.Entry_Timings[f"{train}_{day}"].keys())[0]]
            for train, day in obj.trains))

            solver = cp_model.CpSolver()
            solver.parameters.max_time_in_seconds = 9000
            solver.parameters.num_search_workers = 1
            solver.parameters.relative_gap_limit = 0.03
            solver.parameters.log_search_progress = True        
            #with open("model.txt", "w") as f:
                 #f.write(str(obj.model))
            status = solver.Solve(obj.model)

            
            if status == cp_model.OPTIMAL or status == cp_model.FEASIBLE:
             
              '''for train_name in obj.Line_Present:
                     for node in obj.Line_Present[train_name]:
                        for line, p in obj.Line_Present[train_name][node].items():

                            print(train_name,node,line,solver.Value(p))'''

              '''for train in ["22894_3", "20897_3"]:
                    print(train,"Entry_CKU-KKPR:",solver.Value(obj.Entry_Timings[train]["CKU-KKPR"]),
                                "Exit_CKU-KKPR:",solver.Value(obj.Exit_Timings[train]["CKU-KKPR"]),
                                "Duration:",solver.Value(obj.Duration[train]["CKU-KKPR"]))
                    print(train,"Entry_CKU:",solver.Value(obj.Entry_Timings[train]["CKU"]),
                                "Exit_CKU:",solver.Value(obj.Exit_Timings[train]["CKU"]),
                                "Duration:",solver.Value(obj.Duration[train]["CKU"]))
                    print(train,"Entry_KKPR:",solver.Value(obj.Entry_Timings[train]["KKPR"]),
                                "Exit_KKPR:",solver.Value(obj.Exit_Timings[train]["KKPR"]),
                                "Duration:",solver.Value(obj.Duration[train]["KKPR"]))'''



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
                     
            for train in batches[batch_pos]:
                trains.append(train)

            if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
                       print("Objective:", solver.ObjectiveValue())

            else:
                     print("Model not optimal")
                     break
 
            num_trains=len(obj.trains)
 
            if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):

                         for j in range(num_trains):
                                 train,day=obj.trains[j]
                                 train_name=str(train)+"_"+str(day)
                                 for comb in obj.Choice_Connection[train_name].keys():
                                     values= [solver.Value(val) for ke,val in obj.Choice_Connection[train_name][comb].items()]
                                     
                         output_mip=pd.DataFrame(columns=['Train', 'Prev_Block', 'Prev_Block_Line', 'Station','Station_Line','Next_Block', 'Next_Block_Line','Entry_Time', 'Exit_Time'])
 
                         stations=obj.Stations
                         #print(Stations)
                         print("Total Trains when processing output", len(obj.trains))
                         for train,day in obj.trains:
                             train=int(train)
                             
                                                      
                             train_name=str(train)+"_"+str(day)  
                             prev_block="Not_Defined"
                             Connection_prev="Not_Defined"
                             i=0
                             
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
                         return obj, solver
                         #print("abc")
 
            else:
                         print("No optimal solution found.")
            batch_pos+=1
                 
 

if __name__ == "__main__":
    main()
                 