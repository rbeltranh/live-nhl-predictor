import logging
import argparse
from pathlib import Path
from api_call_functions import game_json_into_parquet
from config import DEFAULT_VERBOSE, DEFAULT_PLAY_BY_PLAY_PATH, DEFAULT_PLAY_BY_PLAY_PARSED_PATH


console_handler = logging.StreamHandler()
console_handler.setLevel(logging.INFO)
logger = logging.Logger("ParserLogger")
logger.addHandler(console_handler)

parser = argparse.ArgumentParser()
parser.add_argument("-v", "--verbose", action="store_true", default=DEFAULT_VERBOSE)
args = parser.parse_args()
verbose = args.verbose

games_json_files_path =  Path(DEFAULT_PLAY_BY_PLAY_PATH)
# Finds all .json files in the specified folder only
json_files = list(games_json_files_path.glob("*.json"))

if verbose:
    logger.info(f"Parsing JSON files in {DEFAULT_PLAY_BY_PLAY_PATH}. Sample file names:\n\n{json_files[:5]}")

for game_file in json_files:
    game_json_into_parquet(game_file, v = verbose)
    
if verbose:
    logger.info(f"Finished Parsing the Json files. Saved into the {DEFAULT_PLAY_BY_PLAY_PARSED_PATH} directory")
