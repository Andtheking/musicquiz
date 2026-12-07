import asyncio
import concurrent.futures
import os
import random
import re
from difflib import SequenceMatcher
from urllib.parse import quote

import pykakasi
import requests
import yt_dlp
from pydub import AudioSegment
from ytmusicapi import YTMusic

from utils.env import load_env
from utils.log import log

load_env()

LISTENBRAINZ_API_BASE = "https://api.listenbrainz.org/1"

_LISTENBRAINZ_HTTP_ERROR_HINTS = {
    400: "Richiesta ListenBrainz non valida",
    401: "LISTENBRAINZ_TOKEN non valido o mancante",
    403: "Accesso negato da ListenBrainz",
    404: "Utente ListenBrainz inesistente",
    429: "Rate limit API ListenBrainz superato",
    500: "Errore interno server ListenBrainz",
    502: "Bad gateway ListenBrainz",
    503: "Servizio ListenBrainz temporaneamente non disponibile",
    504: "Timeout gateway ListenBrainz",
}

_USER_CAUSED_HTTP_STATUSES = {404}


class ListenBrainzError(Exception):
    def __init__(self, status_code: int, details: str):
        self.status_code = status_code
        self.details = details
        super().__init__(f"HTTP {status_code}: {details}")


def similar(a, b):
    return SequenceMatcher(None, a, b).ratio()


def search_youtube_music(track_name, track_artist, yt: YTMusic):
    query = f"{track_name} {track_artist}"
    return yt.search(query, limit=4)


def _extract_lb_error_details(resp: requests.Response) -> str:
    try:
        body = resp.json()
        if isinstance(body, dict) and body.get("error"):
            return str(body["error"])
    except ValueError:
        pass
    text = (resp.text or "").strip()
    return text[:300] if text else (resp.reason or "Errore sconosciuto")


def fetch_unique_tracks(username: str, token: str | None = None) -> list[tuple[str, str]]:
    url = f"{LISTENBRAINZ_API_BASE}/user/{quote(username, safe='')}/listens"
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Token {token}"
    else:
        log(f"[ListenBrainz] LISTENBRAINZ_TOKEN non impostato, richiesta pubblica per '{username}'.", tipo="debug")

    log(f"[ListenBrainz] Richiesta ascolti recenti per '{username}' (count=100)...", tipo="debug")
    resp = requests.get(url, headers=headers, params={"count": 100}, timeout=15)

    if resp.status_code != 200:
        details = _extract_lb_error_details(resp)
        if resp.status_code == 429 and resp.headers.get("Retry-After"):
            details = f"{details} (Retry-After: {resp.headers['Retry-After']}s)"
        raise ListenBrainzError(resp.status_code, details)

    data = resp.json()
    payload = data.get("payload") if isinstance(data, dict) else None
    listens = (payload or {}).get("listens") or []

    if not listens:
        log(
            f"[ListenBrainz] Nessun ascolto recente restituito per '{username}' (account senza ascolti).",
            tipo="warning",
        )
        return []

    unique_tracks: list[tuple[str, str]] = []
    seen_tracks: set[tuple[str, str]] = set()
    skipped = 0

    for listen in listens:
        meta = listen.get("track_metadata") or {}
        title = (meta.get("track_name") or "").strip()
        artist_name = (meta.get("artist_name") or "").strip()

        if not title or not artist_name:
            skipped += 1
            continue

        key = (title.lower(), artist_name.lower())
        if key not in seen_tracks:
            seen_tracks.add(key)
            unique_tracks.append((title, artist_name))

    if not unique_tracks:
        log(
            f"[ListenBrainz] Nessun ascolto valido trovato per '{username}' "
            f"(ricevuti={len(listens)}, scartati={skipped}).",
            tipo="warning",
        )
        return []

    log(
        f"[ListenBrainz] Profilo '{username}': ricevuti {len(listens)} ascolti recenti "
        f"({len(unique_tracks)} unici, {skipped} scartati)."
    )
    return unique_tracks


def random_track(username: str, token: str | None = None) -> tuple[str, str] | None:
    tracks = fetch_unique_tracks(username, token=token)
    if not tracks:
        return None
    chosen_title, chosen_artist = random.choice(tracks)
    log(f"[ListenBrainz] Estratta per '{username}': '{chosen_title}' - '{chosen_artist}'.")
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


def _fetch_listenbrainz_tracks_sync(username: str) -> list[tuple[str, str]]:
    token = (os.getenv("LISTENBRAINZ_TOKEN") or "").strip() or None
    return fetch_unique_tracks(username, token=token)


async def _prepare_audio_for_track(
    track: tuple[str, str],
    username: str,
    yt: YTMusic,
    ydl_opts: dict,
) -> tuple[tuple | None, str | None]:
    try:
        search_results = await asyncio.to_thread(search_youtube_music, track[0], track[1], yt)
    except Exception as e:
        reason = f"Errore ricerca YTMusic per '{track[0]} - {track[1]}' ({type(e).__name__}: {e})"
        log(f"[YTMusic] {reason} [profilo='{username}']", tipo="error", exc_info=e)
        return None, reason

    if not search_results:
        reason = f"Nessun risultato YTMusic per '{track[0]} - {track[1]}'"
        log(f"[YTMusic] {reason} [profilo='{username}'].", tipo="warning")
        return None, reason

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
        reason = f"Nessun video valido (<600s) su YTMusic per '{track[0]} - {track[1]}'"
        log(f"[YTMusic] {reason} [profilo='{username}'].", tipo="warning")
        return None, reason

    log(f"[yt-dlp] Avvio download audio '{selected_info.get('title')}' ({selected_link})...")
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        downloaded = await download_with_timeout(ydl, selected_link)
        if not downloaded:
            return None, f"Download audio fallito o scaduto per {selected_link}"

    try:
        await asyncio.to_thread(cut_random_15s, file_path, file_path)
    except Exception as e:
        reason = f"Errore taglio/esportazione audio '{file_path}' ({type(e).__name__}: {e})"
        log(f"[Audio] {reason}", tipo="error", exc_info=e)
        return None, reason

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
    return (formatted_track, file_path), None


async def fetch_quiz_track(username: str) -> tuple[tuple | None, str | None]:
    if not username or not str(username).strip():
        reason = "Username ListenBrainz vuoto o nullo"
        log(f"[ListenBrainz] {reason} passato a fetch_quiz_track().", tipo="warning")
        return None, reason

    username = str(username).strip()
    log(f"[ListenBrainz] Avvio fetch profilo '{username}'...")

    try:
        unique_tracks = await asyncio.to_thread(_fetch_listenbrainz_tracks_sync, username)
    except ListenBrainzError as e:
        hint = _LISTENBRAINZ_HTTP_ERROR_HINTS.get(e.status_code, "Errore API ListenBrainz")
        is_user_error = e.status_code in _USER_CAUSED_HTTP_STATUSES
        reason = f"ListenBrainz HTTP {e.status_code} ({hint}): {e.details}"
        log(
            f"[ListenBrainz] {reason} [profilo='{username}']",
            send_with_bot=not is_user_error,
            tipo="warning" if is_user_error else "error",
        )
        return None, reason
    except requests.exceptions.Timeout as e:
        reason = f"Timeout richiesta ListenBrainz: {e}"
        log(f"[ListenBrainz] {reason} [profilo='{username}']", send_with_bot=True, tipo="error", exc_info=e)
        return None, reason
    except requests.exceptions.RequestException as e:
        reason = f"Errore di rete ListenBrainz ({type(e).__name__}): {e}"
        log(f"[ListenBrainz] {reason} [profilo='{username}']", send_with_bot=True, tipo="error", exc_info=e)
        return None, reason
    except ValueError as e:
        reason = f"Risposta JSON non valida da ListenBrainz: {e}"
        log(f"[ListenBrainz] {reason} [profilo='{username}']", send_with_bot=True, tipo="error", exc_info=e)
        return None, reason
    except Exception as e:
        reason = f"Errore imprevisto ({type(e).__name__}): {e}"
        log(f"[ListenBrainz] {reason} [profilo='{username}']", send_with_bot=True, tipo="error", exc_info=e)
        return None, reason

    if not unique_tracks:
        return None, "Nessun ascolto recente disponibile su questo profilo ListenBrainz"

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

    candidates = random.sample(unique_tracks, k=min(3, len(unique_tracks)))
    last_reason = None
    for idx, track in enumerate(candidates, start=1):
        log(f"[ListenBrainz] Tentativo brano {idx}/{len(candidates)} per '{username}': '{track[0]}' - '{track[1]}'.")
        prepared, reason = await _prepare_audio_for_track(track, username, yt, ydl_opts)
        if prepared is not None:
            return prepared, None
        last_reason = reason

    return None, last_reason


async def Main(username: str):
    result, _ = await fetch_quiz_track(username)
    return result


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
