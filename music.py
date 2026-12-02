import asyncio
import concurrent.futures
import os
import random
import re
from difflib import SequenceMatcher

import pykakasi
import pylast
import spotipy
import yt_dlp
from pydub import AudioSegment
from ytmusicapi import YTMusic

from utils.env import load_env
from utils.log import log

load_env()

sp = spotipy.Spotify(auth_manager=spotipy.SpotifyOAuth(
    client_id=os.getenv("SPOTIFY_CLIENT_ID"),
    client_secret=os.getenv("SPOTIFY_CLIENT_SECRET"),
    redirect_uri="http://localhost:5500/callback",
    scope=None
))
PLAYLIST_ID = "37i9dQZEVXbIQnj7RRhdSX"

_LASTFM_WS_ERROR_HINTS = {
    "6": "Utente Last.fm inesistente o parametri non validi",
    "8": "Operazione Last.fm fallita lato server",
    "10": "LASTFM_API_KEY non valida",
    "11": "Servizio Last.fm offline",
    "16": "Servizio Last.fm temporaneamente non disponibile",
    "17": "Cronologia ascolti privati o autenticazione richiesta",
    "26": "LASTFM_API_KEY sospesa",
    "29": "Rate limit API Last.fm superato",
}

_USER_CAUSED_WS_STATUSES = {"6", "17"}


def similar(a, b):
    return SequenceMatcher(None, a, b).ratio()


def search_youtube_music(track_name, track_artist, yt: YTMusic):
    query = f"{track_name} {track_artist}"
    return yt.search(query, limit=4)


def random_from_top50_spotify():
    results = sp.playlist(PLAYLIST_ID)
    if results['items']:
        tracks = results['items']
        random_track_item = random.choice(tracks)
        track_name = random_track_item['track']['name']
        artist_name = random_track_item['track']['artists'][0]['name']
        log(f"[Spotify] Canzone casuale dalla Top 50 Italia: {track_name} - {artist_name}")
    else:
        log("[Spotify] Non ci sono tracce nella playlist Top 50 Italia.", tipo="warning")


def random_track(network: pylast._Network, username: str) -> tuple[str, str] | None:
    log(f"[Last.fm] Richiesta tracce recenti per '{username}' (limit=150)...", tipo="debug")
    top_tracks = network.get_user(username).get_recent_tracks(limit=150)

    if not top_tracks:
        log(
            f"[Last.fm] Nessuna traccia recente restituita per '{username}' "
            "(account senza scrobble oppure ascolti recenti nascosti dalle impostazioni privacy).",
            tipo="warning",
        )
        return None

    unique_tracks = []
    seen_titles = set()
    skipped = 0

    for played in top_tracks:
        track_obj = getattr(played, "track", None)
        title = getattr(track_obj, "title", None) if track_obj else None
        artist_obj = getattr(track_obj, "artist", None) if track_obj else None
        artist_name = getattr(artist_obj, "name", None) if artist_obj else None

        if not title or not artist_name:
            skipped += 1
            continue

        if title not in seen_titles:
            seen_titles.add(title)
            unique_tracks.append((title, artist_name))

    if not unique_tracks:
        log(
            f"[Last.fm] Nessuna traccia valida trovata per '{username}' "
            f"(ricevute={len(top_tracks)}, scartate={skipped}).",
            tipo="warning",
        )
        return None

    chosen_title, chosen_artist = random.choice(unique_tracks)
    log(
        f"[Last.fm] Profilo '{username}': ricevute {len(top_tracks)} tracce recenti "
        f"({len(unique_tracks)} uniche, {skipped} scartate). Estratta: '{chosen_title}' - '{chosen_artist}'."
    )
    return (chosen_title, chosen_artist)


def format_title(title, artist=None) -> str | tuple[str, str]:
    titoli_regex = [
        (r"(.*) - Single", r"\1"),
        (r"(.*) - EP", r"\1"),
        (r"(.+) \(prod.+\)", r"\1"),
        (r"(.+)\(Lyric.+", r"\1"),
        (r"(.+)\(feat.+", r"\1"),
        (r"(.+)\(/w.+", r"\1"),
        (r"(.+)\(con.+", r"\1"),
        (r"(.+)\(Official.+", r"\1"),
    ]

    artisti_regex = [
        (r"(.+), (.+)", r"\1"),
        (r"(.+) e .+", r"\1"),
        (r"Theø.+", r"LA SAD"),
        (r"Fiks.+", r"LA SAD"),
        (r"Plant.+", r"LA SAD"),
        (r"tha supreme", r"thasup"),
        (r"thasup", r"thasup"),
        (r"La Sad", r"LA SAD"),
        (r"(Theø.*Plant.*Fiks|Theø.*Fiks.*Plant|Plant.*Theø.*Fiks|Plant.*Fiks.*Theø|Fiks.*Theø.*Plant|Fiks.*Plant.*Theø)", r"La Sad"),
    ]

    if title is not None:
        for i in titoli_regex:
            title = re.sub(i[0], i[1], title)

    if artist is not None:
        for i in artisti_regex:
            artist = re.sub(i[0], i[1], artist, flags=re.IGNORECASE)

    if artist:
        return (title, artist)
    else:
        return title


kks = pykakasi.kakasi()


async def download_with_timeout(ydl: yt_dlp.YoutubeDL, video_link: str, timeout: int = 300) -> bool:
    loop = asyncio.get_running_loop()
    with concurrent.futures.ThreadPoolExecutor() as pool:
        try:
            await asyncio.wait_for(loop.run_in_executor(pool, ydl.download, video_link), timeout=timeout)
            return True
        except asyncio.TimeoutError:
            log(f"[yt-dlp] Download interrotto per timeout ({timeout}s): {video_link}", tipo="warning")
            return False
        except Exception as e:
            log(f"[yt-dlp] Errore durante il download di {video_link}", tipo="error", exc_info=e)
            return False


def cut_random_15s(file_path: str, output_path: str):
    audio = AudioSegment.from_file(file_path)
    duration = len(audio)  # Durata in millisecondi

    if duration <= 15000:
        log(f"[Audio] File '{file_path}' troppo corto ({duration}ms <= 15000ms), esportato intero.", tipo="warning")
        audio.export(output_path, format="mp3")
        return

    start_time = random.randint(0, duration - 15000)
    end_time = start_time + 15000

    cut_audio = audio[start_time:end_time]
    cut_audio.export(output_path, format="mp3")
    log(f"[Audio] Tagliati 15s da '{file_path}' ({start_time}ms-{end_time}ms su {duration}ms).", tipo="debug")


def _fetch_lastfm_track_sync(username: str) -> tuple[str, str] | None:
    api_key = os.getenv("LASTFM_API_KEY")
    api_secret = os.getenv("LASTFM_API_SECRET")

    if not api_key or not api_secret:
        log(
            f"[Last.fm] Credenziali mancanti (LASTFM_API_KEY={'OK' if api_key else 'MANCANTE'}, "
            f"LASTFM_API_SECRET={'OK' if api_secret else 'MANCANTE'}). Impossibile interrogare '{username}'.",
            send_with_bot=True,
            tipo="error",
        )
        return None

    network = pylast.LastFMNetwork(api_key=api_key, api_secret=api_secret)
    return random_track(network, username)


async def Main(username: str):
    if not username or not str(username).strip():
        log("[Last.fm] Username vuoto o nullo passato a Main().", tipo="warning")
        return None

    username = str(username).strip()
    log(f"[Last.fm] Avvio fetch profilo '{username}'...")

    try:
        track = await asyncio.to_thread(_fetch_lastfm_track_sync, username)
    except pylast.WSError as e:
        status = str(e.status)
        hint = _LASTFM_WS_ERROR_HINTS.get(status, "Errore web service Last.fm")
        is_user_error = status in _USER_CAUSED_WS_STATUSES
        log(
            f"[Last.fm] WSError per profilo '{username}' (status={status}, {hint}): {e.details}",
            send_with_bot=not is_user_error,
            tipo="warning" if is_user_error else "error",
            exc_info=e,
        )
        return None
    except pylast.NetworkError as e:
        log(
            f"[Last.fm] NetworkError durante il fetch del profilo '{username}': {e}",
            send_with_bot=True,
            tipo="error",
            exc_info=e,
        )
        return None
    except pylast.MalformedResponseError as e:
        log(
            f"[Last.fm] Risposta XML/JSON non valida da Last.fm per profilo '{username}': {e}",
            send_with_bot=True,
            tipo="error",
            exc_info=e,
        )
        return None
    except pylast.PyLastError as e:
        log(
            f"[Last.fm] Errore PyLast per profilo '{username}': {e}",
            send_with_bot=True,
            tipo="error",
            exc_info=e,
        )
        return None
    except Exception as e:
        log(
            f"[Last.fm] Errore imprevisto durante il fetch del profilo '{username}'",
            send_with_bot=True,
            tipo="error",
            exc_info=e,
        )
        return None

    if track is None:
        return None

    yt = YTMusic()
    ydl_opts = {
        'outtmpl': 'music/%(title)s.%(ext)s',
        'format': 'bestaudio[abr<=128]/best',
        'postprocessors': [{
            'key': 'FFmpegExtractAudio',
            'preferredcodec': 'mp3',
            'preferredquality': '5',
        }],
    }

    try:
        search_results = await asyncio.to_thread(search_youtube_music, track[0], track[1], yt)
    except Exception as e:
        log(
            f"[YTMusic] Errore ricerca per '{track[0]} - {track[1]}' (profilo '{username}')",
            tipo="error",
            exc_info=e,
        )
        return None

    if not search_results:
        log(
            f"[YTMusic] Nessun risultato trovato per '{track[0]} - {track[1]}' (profilo '{username}').",
            tipo="warning",
        )
        return None

    log(f"[YTMusic] Trovati {len(search_results)} risultati per '{track[0]} - {track[1]}'.", tipo="debug")

    selected_link = None
    selected_info = None
    file_path = None

    for idx, result in enumerate(search_results):
        video_id = result.get('videoId')
        if not video_id:
            log(f"[YTMusic] Risultato #{idx} senza videoId ({result.get('resultType')}), salto.", tipo="debug")
            continue

        video_link = f"https://music.youtube.com/watch?v={video_id}"
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = await asyncio.to_thread(ydl.extract_info, url=video_link, download=False)
                candidate_path = os.path.splitext(ydl.prepare_filename(info))[0] + '.mp3'
        except Exception as e:
            log(f"[yt-dlp] Errore extract_info per {video_link}", tipo="warning", exc_info=e)
            continue

        duration = info.get('duration') or 0
        if duration > 600:
            log(f"[yt-dlp] Risultato #{idx} troppo lungo ({duration}s > 600s): {video_link}", tipo="debug")
            continue

        selected_link = video_link
        selected_info = info
        file_path = candidate_path
        break

    if not selected_link or not selected_info or not file_path:
        log(
            f"[YTMusic] Nessun video valido (<600s) trovato per '{track[0]} - {track[1]}' (profilo '{username}').",
            tipo="warning",
        )
        return None

    log(f"[yt-dlp] Avvio download audio '{selected_info.get('title')}' ({selected_link})...")
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        downloaded = await download_with_timeout(ydl, selected_link)
        if not downloaded:
            return None

    try:
        await asyncio.to_thread(cut_random_15s, file_path, file_path)
    except Exception as e:
        log(f"[Audio] Errore durante il taglio/esportazione di '{file_path}'", tipo="error", exc_info=e)
        return None

    video_title = selected_info.get('title') or track[0]
    video_channel = selected_info.get('channel') or selected_info.get('uploader') or track[1]
    video_uploader = selected_info.get('uploader') or video_channel

    result = kks.convert(video_title)
    result2 = kks.convert(video_channel)
    # FIXME: Che schifo ti prego sistema
    formatted_track = (
        (track[0], video_title, " ".join([item['hepburn'] for item in result])),  # Titolo
        (track[1], video_uploader, " ".join([item['hepburn'] for item in result2])),  # Artista
    )

    log(f"[Quiz] Traccia pronta per '{username}': '{track[0]}' - '{track[1]}' ({file_path})")
    return (formatted_track, file_path)


if __name__ == "__main__":
    track = asyncio.run(Main('Mau428'))[0]
    guessed = False
    while not guessed:
        guess = input("Indovina la canzone:")
        guess = format_title(guess)
        for i in track[0]:
            correct = format_title(i)
            if similar(correct.lower(), guess.lower()) > 0.8:
                guessed = True
                break
        print("Bravo!" if guessed else "No!")
