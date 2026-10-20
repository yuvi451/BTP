import pandas as pd
import random
#Class of filtering trains such that trains entering the section on Monday should only be included
class Filtering:

    def __init__(self, list_of_trains, train_master_filepath, train_schedule_visualisation_filepath, count_of_trains=100):
        
        self.count_of_trains=count_of_trains
        modified_train_list=self.reverse_trains(train_schedule_visualisation_filepath)
        #Input of csv files to dataframe
        self.df_train_master=pd.read_csv(train_master_filepath,low_memory=False)
        self.df_train_schedule=pd.read_csv(train_schedule_visualisation_filepath, low_memory=False)

        #List of trains
        list_of_trains=self.df_train_schedule['MAVTRAINNUMBER'].unique()
        #print("Full count of trains", len(list_of_trains))
        self.Entry_time={} #List for storing entry time of trains
        self.travel_time={}
        self.final_train_list=[] #Final list of trains
        trains_daily_count=[0,0,0,0,0,0,0]
        self.days={}
        self.day_Entry_time={}
        self.daywise_train_list={}
        for d in range(7):
            self.daywise_train_list[d]=[]
        for train in list_of_trains:
            
            self.days[train]=[0,0,0,0,0,0,0]
            if((isinstance(train, str))): #Check for trainnumbers which are strings
                print("Found")
        
            try:
                days=(self.df_train_master[self.df_train_master['MAVTRAINNUMBER']==str(train)]['MAVDAYSOFSRVC'].to_list()[0]) #Check for days of week on which the train starts from train master
                days=days.split(",")
                for index in range(4):
                    trains_daily_count[index]+=int(days[index])
                self.Entry_time[train]=[]
                self.travel_time[train]=self.df_train_schedule[self.df_train_schedule['MAVTRAINNUMBER']==train]['MANWTTARVL'].to_list()[-1]-self.df_train_schedule[self.df_train_schedule['MAVTRAINNUMBER']==train]['MANWTTARVL'].to_list()[0]
                for i in range(7):
                    if(int(days[i])==1):
                        self.days[train][i]=1
                        #Appending the entry time of trains for all instances of the week 
                        self.Entry_time[train].append((i*86400+self.df_train_schedule[self.df_train_schedule['MAVTRAINNUMBER']==train]['MANWTTARVL'].to_list()[0])%(86400*7)) #All the starting time for train for a given week
                
                self.day_Entry_time[train]= self.df_train_schedule[self.df_train_schedule['MAVTRAINNUMBER']==train]['MANWTTARVL'].to_list()[0]

                #Filtering trains on basis of train number and modification in train name to store info on day
                if(int(str(train)[0])!=3 and int(str(train)[0])!=4 and int(str(train)[0])!=9 and train<=99999):
                    self.final_train_list.append(train)

                self.df_temp=self.df_train_schedule[self.df_train_schedule['MAVTRAINNUMBER']==train]
                entry_time=self.df_temp['MANWTTARVL'].to_list()[0]
                self.df_temp=self.df_temp[self.df_temp['MANWTTARVL']==entry_time]
                
                
            except Exception as e:
                continue
                print("Error type:", type(e).__name__)
        
        list=[(train, self.day_Entry_time[train]) for train in self.final_train_list ]

        list_sorted = sorted(list, key=lambda x: x[1])
        #print("Length of trains", len(list_sorted))
        list=[(train, self.travel_time[train]) for train in self.final_train_list]
        list_sorted = sorted(list, key=lambda x: x[1])
        list_temp=[]
        i=0; j=len(list_sorted)-1
        while(i<j):
            list_temp.append(list_sorted[i])
            list_temp.append(list_sorted[j])
            i+=1
            j-=1
        if(i==j):
            list_temp.append(list_sorted[i])
        list_sorted=list_temp

        p_left=0
        p_right=-1
        
        daywise_list = [[] for _ in range(7)]
        self.final_train_list=[train for train, entry_time in list_sorted][p_left:]
        self.final_train_list=[train for train in self.final_train_list if train in modified_train_list]
        for day in range(7):
            for train in list_of_trains:
                if(self.days[train][day]==1):
                    daywise_list[day].append(train)
                #if(day==6 and self.days[train][day]==1):
                   #print("Days of movement of train", train, self.days[train], self.Entry_time[train])
        self.daywise_list=daywise_list
        
        list_of_trains_final=[]
        list_of_trains=[train for train, entry_time in list_sorted]
        
        trains_excluded=[]
        
       
        #Only considering trains on Monday
        #Considering trains on all days:
        for day in range(7):
            for train in list_of_trains[:]:
                if(train in trains_excluded):
                     continue
                if(self.days[train][day]==1):
                    list_of_trains_final.append((train,day))
        self.final_train_list=list_of_trains_final
        for train in self.final_train_list:
            entry_time_train=(train[1]*86400 + self.day_Entry_time[train[0]])%(86400*7)
            self.daywise_train_list[entry_time_train//86400].append(train)

        ### To modify the number of trains to be considered in the model
        p_left=0; p_right=-1
        self.final_train_list=self.final_train_list[p_left:]
        #print("List of Trains", self.final_train_list)
        
        
    def reverse_trains(self,train_schedule_filtered):
        self.df_train_schedule_filtered = pd.read_csv(train_schedule_filtered, low_memory=False)
        modified_train_list=[]
        trains=self.df_train_schedule_filtered['MAVTRAINNUMBER'].unique()
        c=0
        for train in trains:
            route_station=self.df_train_schedule_filtered[self.df_train_schedule_filtered['MAVTRAINNUMBER']==train]['MAVSTTNCODE'].to_list()
            route_block=self.df_train_schedule_filtered[self.df_train_schedule_filtered['MAVTRAINNUMBER']==train]['MAVBLCKSCTN'].to_list()
            if(len(route_station)> len(list(set(route_station)))):
                c+=1
            else:
                modified_train_list.append(train)
        return modified_train_list
    


#Filtering([],r'/home/apurv/timetabling/Time_Tabling/precisionTimetabling/Data/Time Tabling CRIS/01_May_2025/Train_Master.csv',
          #r'/home/apurv/timetabling/Time_Tabling/CP_model/Train_Schedule_Visualisation_4.csv')
#Filtering([],r'C:\Users\Asus\Documents\Railways Project\Time Tabling\precisionTimetabling\Data\Time Tabling CRIS\01_May_2025\Train_Master.csv',
          #r'C:\Users\Asus\Documents\Railways Project\Time Tabling\CP model\Train_Schedule_Visualisation_4.csv')
