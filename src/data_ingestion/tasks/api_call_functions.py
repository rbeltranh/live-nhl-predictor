import json 
from nhlpy import NHLClient
from pathlib import Path
from functools import partial
from itertools import chain
import pandas as pd
import logging
from config import DEFAULT_GAMES_FILE_PATH, DEFAULT_VERBOSE, DEFAULT_PLAY_BY_PLAY_PATH, DEFAULT_PLAY_BY_PLAY_PARSED_PATH

# setup

console_handler = logging.StreamHandler()
console_handler.setLevel(logging.INFO)
logger = logging.Logger("APIFunctionsLogger")
logger.addHandler(console_handler)

USED_PBP_FIELDS = ['id', 'season', 'gameType', 'gameDate', 'venue', 'startTimeUTC', 'awayTeam', 'homeTeam', 'plays', 'rosterSpots', 'regPeriods']
# Part 1. Map Teams to IDs

client = NHLClient()

teams = client.teams.teams() # maps team abbr, name, conference, franchise_id

team_map = {}

for team in teams:
    team_map[team["abbr"]] = team["name"]
    

# Part 2: Fetch all game ids for the last 4 seasons

season_starters = range(2021,2026)

all_seasons = [str(season_starter) + str(season_starter+1)  for season_starter in season_starters]

# get a map for game_id, season, home_team_name, away_team_score, home_team_score

team_abbrs = list(team_map.keys())

def get_season_data(season:str, v:bool = DEFAULT_VERBOSE):
    for team in team_abbrs:
        team_raw_schedule = client.schedule.team_season_schedule(team, season)
        if v:
            logger.info(f"INFO: Downloading games for team {team} in the {season} season")
        games = team_raw_schedule["games"]
        games_data = [{
            "game_id" : game["id"],
            "season" : season,
            "away_team_score": game["awayTeam"].get("score"),
            "home_team_score": game["homeTeam"].get("score"),
            "home_team_name" : game["homeTeam"].get("abbrev"),
            "away_team_name" : game["awayTeam"].get("abbrev")
        } for game in games if game["gameType"] == 2 and game["homeTeam"]["abbrev"] == team]
        
        yield from games_data
            
        
def save_seasons_data(v:bool = DEFAULT_VERBOSE):
    
    games_destination = DEFAULT_GAMES_FILE_PATH
    games_path = Path(games_destination)
    
    if games_path.exists():
        if v:
            logger.info(f"File already exists, skipping")
        return None

    all_games = map(partial(get_season_data, v=v), all_seasons)

    games_df = pd.DataFrame(chain.from_iterable(all_games))

    if v:
        logger.info(games_df.shape)
        logger.info(games_df.head())
        logger.info(f"Are games unique?: {games_df["game_id"].is_unique}")
        logger.info(games_df.groupby("season")["game_id"].nunique())

    # Save so you don't have to hit the API again (needs pyarrow)
    games_df.to_parquet(DEFAULT_GAMES_FILE_PATH, index=False)
    
    
def save_json_from_game(game_id, v: bool = DEFAULT_VERBOSE) -> dict:
    file_path = Path(f"{DEFAULT_PLAY_BY_PLAY_PATH}{game_id}.json")
    if file_path.exists():
        if v:
            logger.info(f"File {file_path} already exists, skipping")
        return None

    file_path.parent.mkdir(parents=True, exist_ok=True)

    pbp = client.game_center.play_by_play(game_id=game_id)
    pbp = {k: val for k, val in pbp.items() if k in USED_PBP_FIELDS}

    if v:
        away = pbp["awayTeam"]["abbrev"]
        home = pbp["homeTeam"]["abbrev"]
        logger.info(f"Saving game {game_id}: {away}@{home} {pbp['gameDate']} in {file_path}")

    with open(file_path, "w") as f:
        json.dump(pbp, f)
        

def process_game_json(json_file:str):

    with open(json_file) as f:
        raw = json.load(f)

    raw.keys()

    keys_to_keep = ["id",
                    "season",
                    "gameDate", 
                    "venue", #default
                    "awayTeam", # abbrev, sog
                    "homeTeam", # abbrev, sog
                    "plays", # unzip the whole thing
                    ]

    raw_filtered = {k: val for k, val in raw.items() if k in keys_to_keep}

    raw_filtered["away_team_sog"] = raw_filtered["awayTeam"]["sog"]
    raw_filtered["away_team"] = raw_filtered["awayTeam"]["abbrev"]
    raw_filtered["home_team_sog"] = raw_filtered["homeTeam"]["sog"]
    raw_filtered["home_team"] = raw_filtered["homeTeam"]["abbrev"]
    raw_filtered.pop("awayTeam"), raw_filtered.pop("homeTeam")

    '''
    So there are three dataframes that have to be joined together *per game*:

    - plays_df: dataframe with plays information: event_id, period_description, time in period, time remaining, type of play and details
    - plays_details_df: detailed information for the play - coordinates, zone, blocking player ids
    - period_info_df: information for the period where the play was in
    - match_df: dataframe with the raw information for the game, id, away team and SOGs
    '''

    unused_details_cols = ["highlightClipSharingUrl",
        "highlightClipSharingUrlFr",
        "highlightClip",
        "highlightClipFr",
        "discreteClip"]

    plays = raw_filtered.pop("plays")

    # Closes equivalent in pandas of .withColumn()
    plays_df =  pd.DataFrame(plays)

    plays_df["details"] = [
        {**(d if isinstance(d, dict) else {}), "eventId": event_id}
        for event_id, d in zip(plays_df["eventId"], plays_df["details"])
    ]

    plays_df["periodDescriptor"] = [
        {**(d if isinstance(d, dict) else {}), "eventId": event_id}
        for event_id, d in zip(plays_df["eventId"], plays_df["periodDescriptor"])
    ]

    try:
        plays_df.pop("pptReplayUrl")
    except KeyError:
        logger.warning(f"Key pptReplayUrl does not exist for plays in game {raw_filtered["id"]}")
    period_info_df =  pd.json_normalize(plays_df.pop("periodDescriptor"))
    details_df = pd.json_normalize(plays_df.pop("details"))
    for col in unused_details_cols:
        if col in details_df.columns:
            details_df.pop(col)
            
    print(plays_df.shape, period_info_df.shape, details_df.shape)

    complete_df = plays_df.merge(period_info_df, on = "eventId").merge(details_df, on = "eventId")
    for key, value in raw_filtered.items():
        complete_df[key] = value
        
    return complete_df


def game_json_into_parquet(json_file_path: str, v: bool):
    game_df = process_game_json(json_file_path)
    game_id = game_df["id"].iloc[0]
    destination_parquet_file = DEFAULT_PLAY_BY_PLAY_PARSED_PATH + str(game_id) + ".parquet"
    if v:
        logger.info(f"Saving parquet file to {destination_parquet_file}")
        
    file_path = Path(destination_parquet_file)
    file_path.parent.mkdir(parents=True, exist_ok=True)
    if file_path.exists():
        if v:
            logger.info(f"File {file_path} already exists, skipping")
    else:
        game_df.to_parquet(destination_parquet_file)