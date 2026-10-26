import pandas as pd

def day_to_week(path_train_master, path_output_timetable):
    df_schedule=pd.read_excel(path_output_timetable)
    df_train_master=pd.read_csv(path_train_master)
    df_fullweek_output=pd.DataFrame(columns=df_schedule.columns[:])
    for index,row in df_schedule.iterrows():
        train=row['Train'].split("_")[0]
        print(row['Train'])
        #train= str(row['Train'])
        
        prev_block= row['Prev_Block']
        prev_block_line=row['Prev_Block_Line']
        station= row['Station']
        station_line= row['Station_Line']
        next_block= row['Next_Block']
        next_block_line= row['Next_Block_Line']
        entry_time= row['Entry_Time']
        exit_time=row['Exit_Time']
        block_exit_time=row['Block_Exit_Time']
        train_freq=df_train_master[df_train_master['MAVTRAINNUMBER']==str(train)]['MAVDAYSOFSRVC'].to_list()
        if(len(train_freq)==0):
            print("Skipping",train)
            continue
        train_freq=train_freq[0].split(",")
        #print(train_freq)
        for day in range(7):
            if train_freq[day]=='1':
                train_new=train+"_"+str(day)
                entry_time_new=entry_time+86400*day
                exit_time_new=86400*day+exit_time
                block_exit_time_new=86400*day+block_exit_time
                df_fullweek_output.loc[len(df_fullweek_output)]=[train_new, prev_block, prev_block_line, station, station_line,next_block, next_block_line, entry_time_new, exit_time_new,block_exit_time_new]
                train_new=train_new+"_Week_Up"
                entry_time_new=entry_time+86400*day+604800
                exit_time_new=86400*day+exit_time+604800
                block_exit_time_new=86400*day+block_exit_time+604800
                df_fullweek_output.loc[len(df_fullweek_output)]=[train_new, prev_block, prev_block_line, station, station_line,next_block, next_block_line, entry_time_new, exit_time_new,block_exit_time_new]
                                

    df_fullweek_output = df_fullweek_output.sort_values(
    by=["Train", "Entry_Time"],ascending=[True, True]).reset_index(drop=True)
    print(df_schedule.shape)
    print(df_fullweek_output.shape)
    df_fullweek_output.to_excel("MIP_Output_modified.xlsx")

def sort_block(x):
    if pd.isna(x) or str(x).strip() == "":
        return x
    return "-".join(sorted(str(x).split("-")))


def overlap():
    # Load Excel
    df = pd.read_excel(
        "MIP_Output_modified.xlsx",
        sheet_name="Sheet1"
    )

    # Create canonical block name
    df["Block_Sorted"] = df["Next_Block"].apply(sort_block)


    # Sort for correct comparison
    df = df.sort_values(
        by=["Block_Sorted", "Next_Block_Line", "Exit_Time"]
    )

    # Previous exit time within same station & line
    df["prev_exit"] = df.groupby(
        ["Block_Sorted", "Next_Block_Line"]
    )["Block_Exit_Time"].shift(1)

    # Overlap condition
    overlaps = df[
        df["Exit_Time"] < df["prev_exit"]
    ]

    # Show conflicts
    print(overlaps[[
        "Train", "Block_Sorted", "Next_Block_Line",
        "Entry_Time", "Exit_Time", "prev_exit","Block_Exit_Time"
    ]])

day_to_week(r'C:\Users\Asus\Documents\Railways Project\Time Tabling\precisionTimetabling\Data\Time Tabling CRIS\01_May_2025\Train_Master.csv',
            r'C:\Users\Asus\Documents\Railways Project\Time Tabling\CP model\MIP_Output_modified.xlsx')

def station_overlap():
    # Load Excel
    df = pd.read_excel(
        "MIP_Output_modified.xlsx",
        sheet_name="Sheet1"
    )

    # Create canonical block name
    df["Station_Sorted"] = df["Station"]


    # Sort for correct comparison
    df = df.sort_values(
        by=["Station_Sorted", "Station_Line", "Entry_Time", "Exit_Time"]
    )

    # Previous exit time within same station & line
    df["prev_exit"] = df.groupby(
        ["Station_Sorted", "Station_Line"]
    )["Exit_Time"].shift(1)

    # Overlap condition
    overlaps = df[
        df["Entry_Time"] < df["prev_exit"]
    ]

    # Show conflicts
    print(overlaps[[
        "Train", "Station_Sorted", "Station_Line",
        "Entry_Time", "Exit_Time", "prev_exit"
    ]])

#day_to_week(r'C:\Users\Asus\Documents\Railways Project\Time Tabling\precisionTimetabling\Data\Time Tabling CRIS\01_May_2025\Train_Master.csv',
            #r'C:\Users\Asus\Documents\Railways Project\Time Tabling\CP model\MIP_Output_BTP.xlsx')
overlap()



