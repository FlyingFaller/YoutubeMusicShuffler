import time
import random
from ytmusicapi import YTMusic
import collections
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
import pandas as pd

# --- CONFIGURATION ---
# Paste the ID of the collaborative playlist you want to shuffle.
PLAYLIST_ID = "YOUR_PLAYLIST_ID_FROM_URL"


def safe_get(data, path):
    """
    Safely traverses a nested dictionary or list to prevent errors.
    """
    current = data
    for key in path:
        try:
            current = current[key]
        except (KeyError, TypeError, IndexError):
            return None
    return current


def parse_duration(duration_str: str) -> int:
    """Converts a 'M:SS' or 'HH:MM:SS' string to total seconds."""
    if not duration_str:
        return 0
    parts = duration_str.split(':')
    seconds = 0
    try:
        if len(parts) == 3:  # HH:MM:SS
            seconds = int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
        elif len(parts) == 2:  # MM:SS
            seconds = int(parts[0]) * 60 + int(parts[1])
        elif len(parts) == 1:  # SS
            seconds = int(parts[0])
        return seconds
    except (ValueError, TypeError):
        return 0


def get_songs(yt_music_api: YTMusic, playlist_id):
    """
    Fetches all song data from the single, reliable, raw 'browse' endpoint.
    This is the definitive method that contains all necessary fields.
    """
    print("\nStep 1: Fetching all song data from the raw API endpoint...")

    try:
        body = {'browseId': f'VL{playlist_id}'}
        raw_response = yt_music_api._send_request('browse', body)
    except Exception as e:
        print(f"FATAL: Could not fetch raw playlist data. Error: {e}")
        return None

    song_list = []
    # Path to the list of tracks in the raw response
    track_list_path = [
        'contents', 
        'twoColumnBrowseResultsRenderer', 
        'secondaryContents',
        'sectionListRenderer', 
        'contents', 
        0, 
        'musicPlaylistShelfRenderer', 
        'contents'
    ]
    raw_track_list = safe_get(raw_response, track_list_path)

    if not raw_track_list:
        print("ERROR: Could not find the list of tracks in the API response. The structure may have changed.")
        return None

    print(f"Parsing {len(raw_track_list)} songs from the raw response...")
    for track_renderer in raw_track_list:
        # Define a base path for the main item renderer
        item_renderer = safe_get(track_renderer, ['musicResponsiveListItemRenderer'])
        if not item_renderer: continue

        # --- Extract all data using safe_get from the single renderer ---
        
        # IDs needed for moving tracks
        videoId = safe_get(item_renderer, ['playlistItemData', 'videoId'])
        setVideoId = safe_get(item_renderer, ['playlistItemData', 'playlistSetVideoId'])

        # Contributor (our special custom field)
        contributor_path = ['contributorsAvatars', 'avatarStackViewModel', 'avatars', 0, 'avatarViewModel', 'accessibilityText']
        contributor = safe_get(item_renderer, contributor_path) or "Unknown Contibutor"

        # Standard metadata
        title = safe_get(item_renderer, ['flexColumns', 0, 'musicResponsiveListItemFlexColumnRenderer', 'text', 'runs', 0, 'text']) or 'N/A'
        artist = safe_get(item_renderer, ['flexColumns', 1, 'musicResponsiveListItemFlexColumnRenderer', 'text', 'runs', 0, 'text']) or 'N/A'
        duration_str = safe_get(item_renderer, ['flexColumns', 2, 'musicResponsiveListItemFlexColumnRenderer', 'text', 'runs', 0, 'text']) or None
        album = safe_get(item_renderer, ['flexColumns', 3, 'musicResponsiveListItemFlexColumnRenderer', 'text', 'runs', 0, 'text']) or 'N/A'
        
        runtime_seconds = parse_duration(duration_str)

        if not all([title, runtime_seconds, setVideoId, contributor]):
            continue # Skip if essential data for reordering is missing

        song_list.append({
            'title': title,
            'artist': artist,
            'album': album,
            'duration': runtime_seconds,
            'contributor': contributor,
            'videoId': videoId,
            'setVideoId': setVideoId
        })

    print(f"Successfully parsed {len(song_list)} songs.")
    return song_list

def create_basic_shuffle(song_list):
    """
    Applies custom shuffle rules to a list of songs.
    Rule: No two songs from the same contributor back-to-back.
    """
    print("\nStep 2: Creating custom shuffle...")
    if not song_list:
        return []
        
    remaining_tracks = list(song_list)
    random.shuffle(remaining_tracks)
    shuffled_playlist = [remaining_tracks.pop(0)]

    while remaining_tracks:
        last_contributor = shuffled_playlist[-1]['contributor']
        
        found_next_song = False
        for i, next_song in enumerate(remaining_tracks):
            if next_song['contributor'] != last_contributor:
                shuffled_playlist.append(remaining_tracks.pop(i))
                found_next_song = True
                break
        
        if not found_next_song:
            shuffled_playlist.append(remaining_tracks.pop(0))
            
    print("Shuffle logic complete.")
    return shuffled_playlist

def create_balanced_shuffle(song_list, return_playtime_history=False):
    """
    Creates a randomized, shuffled playlist and tracks the history of
    playtime for plotting.

    Args:
        song_data (list): A list of tuples, where each tuple is
                          (title, duration, uploader).

    Returns:
        tuple: A tuple containing:
            - list: The balanced playlist.
            - list: The history of playtime at each step for plotting.
    """
    if not song_list:
        return [], []

    songs_by_uploader = collections.defaultdict(list)
    for song in song_list:
        songs_by_uploader[song['contributor']].append(song)

    # Initialize tracking variables
    playlist = []
    uploader_names = list(songs_by_uploader.keys())
    playtime_by_uploader = {uploader: 0 for uploader in uploader_names}
    playtime_history = [] # To store data for the plot
    last_uploader = None
    total_songs = len(song_list)
    
    # Record the initial state (before any songs are played)
    initial_state = playtime_by_uploader.copy()
    initial_state['song_index'] = 0
    playtime_history.append(initial_state)

    while len(playlist) < total_songs:
        # eligible uploaders are those that:
        # did not have a song just play &&
        # still have songs left to be played
        eligible_uploaders = [
            u for u, songs in songs_by_uploader.items()
            if songs and u != last_uploader
        ]

        # if no eligible uploaders were found:
        # we expand the list to anyone that still has songs left to be played
        # allows back-to-back songs by the same person
        if not eligible_uploaders:
            eligible_uploaders = [
                u for u, songs in songs_by_uploader.items() if songs
            ]

        # if somehow there are still no eligible contributors we have to break
        if not eligible_uploaders:
            break

        
        min_playtime = min(playtime_by_uploader[u] for u in eligible_uploaders)
        prefered_uploaders = [
            u for u in eligible_uploaders
            if playtime_by_uploader[u] == min_playtime
        ]
        chosen_uploader = random.choice(prefered_uploaders)

        uploader_song_list = songs_by_uploader[chosen_uploader]
        next_song = random.choice(uploader_song_list)
        uploader_song_list.remove(next_song)

        playlist.append(next_song)
        
        # Update playtime and record the new state for the plot
        playtime_by_uploader[chosen_uploader] += next_song['duration']
        history_step = playtime_by_uploader.copy()
        history_step['song_index'] = len(playlist)
        playtime_history.append(history_step)
        
        last_uploader = chosen_uploader

    if return_playtime_history:
        return playlist, playtime_history
    else:
        return playlist


def perform_shuffle(yt_music_api, playlist_id, shuffled_song_list):
    """
    Reorders the live YouTube Music playlist to match the shuffled list.
    """
    print("\nStep 3: Performing reorder on YouTube Music...")
    print("This is a slow process. Each song is moved individually to ensure reliability.")
    nsongs = len(shuffled_song_list)
    for i in range(nsongs-1, 0, -1):
        try:
            last_song = shuffled_song_list[i]
            song_to_move = shuffled_song_list[i-1]
            print(f'({nsongs-i}/{nsongs-1}): Moving {song_to_move['title']}')

            song_to_move_id = song_to_move['setVideoId']
            last_song_id = last_song['setVideoId']

            yt_music_api.edit_playlist(
                playlistId=playlist_id,
                # moveItem=(current_track_to_move['setVideoId'], current_track_to_place_after['setVideoId'])
                moveItem = (song_to_move_id, last_song_id)
            )
            time.sleep(1)
        except Exception as e:
            print(f"An error occurred during a move operation: {e}")
            print("Stopping the script to prevent further issues.")
            return

    print("\nPlaylist reordering complete!")

def plot_playtime_progression(playtime_history, savefile=None, block=False):
    """
    Generates and saves a line graph of cumulative playtime progression.

    Args:
        playtime_history (list): A list of dictionaries tracking playtime.
    """
    if not playtime_history:
        print("No data to plot.")
        return

    # Convert history to a pandas DataFrame for easy plotting
    df = pd.DataFrame(playtime_history)
    df.set_index('song_index', inplace=True)
    
    # Create the plot
    plt.style.use('seaborn-v0_8-whitegrid')
    fig, ax = plt.subplots(figsize=(10, 6))
    
    df.plot(kind='line', linestyle='-', ax=ax, linewidth=1)

    # Formatting the plot for clarity
    ax.set_title('Uploader Playtime Progression', fontsize=16)
    ax.set_xlabel('Song Number in Playlist', fontsize=12)
    ax.set_ylabel('Cumulative Playtime (seconds)', fontsize=12)
    ax.legend(title='Uploader')
    
    # Ensure x-axis ticks are integers (1, 2, 3... not 1.5, 2.5)
    ax.xaxis.set_major_locator(mticker.MaxNLocator(integer=True))
    plt.xticks(rotation=0)
    plt.tight_layout()

    # Save the figure
    plt.show(block=block)

    if savefile is not None:
        plt.savefig(savefile, bbox_inches='tight')

# --- MAIN EXECUTION BLOCK ---
if __name__ == "__main__":
    def print_songlist(song_list):
        for i, song in enumerate(song_list):
            print(f"{i+1}. {song['title']} --- {song['setVideoId']}, {song['duration']}.")
    try:
        ytmusic = YTMusic("browser.json") # Must create this file for authentication

        if PLAYLIST_ID == 'YOUR_PLAYLIST_ID_FROM_URL':
            print('You must set a playlist ID. Get it from the playlist URL.')
            exit()

        original_songs = get_songs(ytmusic, PLAYLIST_ID)
        print("\nOriginal Order:")
        print_songlist(original_songs)

        if original_songs:
            shuffled_songs, playtime_history = create_balanced_shuffle(original_songs, return_playtime_history=True)
            print("\nShuffled Order:")
            print_songlist(shuffled_songs)
            plot_playtime_progression(playtime_history, block=True)
            perform_shuffle(ytmusic, PLAYLIST_ID, shuffled_songs)

    except FileNotFoundError:
        print("Fatal: 'browser.json' not found. Please run the OAuth setup first.\n" \
        "See https://ytmusicapi.readthedocs.io/en/1.11.0/setup/browser.html\n" \
        "1. Create a browser.json using the template browser.json.template\n" \
        "2. Open Network tab of inspect element and navigate to the page https://music.youtube.com/library\n" \
        "3. Find the POST to https://music.youtube.com/youtubei/v1/browse?prettyPrint=false\n" \
        "4. In the Request Headers right click and 'copy value' of the Authorization and Cookie into the browser.json template\n" \
        "Note: this file may invalidate after a few minutes.")
    except Exception as e:
        print(f"An unexpected error occurred: {e}")