import asyncio

from telegram import Message, Update
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from jobs.sendQuiz import _active_quiz_chats, sendQuiz, time_limit
from models.models import Chat, Utente
from music import fetch_quiz_track
from utils.answerMessage import rispondi
from utils.log import log


def _cancel_quiz_job(context: ContextTypes.DEFAULT_TYPE, job_id):
    if not job_id:
        return
    try:
        for job in context.job_queue.jobs():
            if job.id == job_id:
                job.job.remove()
                break
    except Exception:
        pass


def _user_facing_fetch_error(error_reason: str | None) -> str:
    reason = error_reason or ""
    if "HTTP 404" in reason:
        return "Non ho trovato un account ListenBrainz con quel nome."
    if "Nessun ascolto recente" in reason:
        return "Non ho trovato ascolti recenti su questo profilo ListenBrainz."
    return "Si è verificato un problema nel recuperare la canzone da ListenBrainz. Riprova più tardi!"


async def startGuess_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    groups = context.match.groupdict()
    username = (groups.get('username') or "").strip()
    if not username and update.effective_user is not None:
        db_user: Utente | None = Utente.get_or_none(Utente.id == update.effective_user.id)
        if db_user and db_user.listenbrainz:
            username = db_user.listenbrainz.strip()

    if not username:
        await rispondi(
            update.effective_message,
            "Non hai un profilo ListenBrainz collegato! Usa `/startGuess <username_listenbrainz>` oppure collegalo con `/setListenBrainz <username_listenbrainz>`.",
            parse_mode=ParseMode.MARKDOWN,
        )
        return

    chat_db: Chat = Chat.get_by_id(update.effective_chat.id)
    if chat_db.guessing:
        log(f"[startGuess] Richiesto da {update.effective_user.name} per '{username}' nella chat {chat_db.title} ({chat_db.id}), ma un quiz è già in corso.")
        await rispondi(update.effective_message, "È già in corso un quiz")
        return

    log(f"[startGuess] Avvio quiz richiesto da {update.effective_user.name} ({update.effective_user.id}) per profilo '{username}' nella chat {chat_db.title} ({chat_db.id}).")
    chat_db.guessing = True
    chat_db.points = True
    chat_db.job_id = context.job_queue.run_once(callback=time_limit, when=10*60, chat_id=chat_db.id, data=chat_db.id).job.id
    chat_db.save()

    # Crea un task per eseguire la logica in modo asincrono e parallelo
    asyncio.create_task(startGuess_task(update, context, username))


async def startGuess_task(update: Update, context: ContextTypes.DEFAULT_TYPE, username: str):
    chat_db: Chat = Chat.get_by_id(update.effective_chat.id)
    mex: Message | None = None

    try:
        mex = await rispondi(update.effective_message, "⏳")

        r, error_reason = await fetch_quiz_track(username)
        if r is None:
            log(
                f"[startGuess] Fetch fallito per profilo '{username}' nella chat {chat_db.title} ({chat_db.id}): {error_reason}",
                tipo="warning",
            )
            await rispondi(
                update.effective_message,
                _user_facing_fetch_error(error_reason),
            )
            try:
                await mex.delete()
            except Exception:
                pass
            _cancel_quiz_job(context, chat_db.job_id)
            chat_db.guessing = False
            chat_db.points = False
            chat_db.job_id = None
            chat_db.save()
            return

        track, file = r

        chat_db.solution_title = '\n'.join(track[0])
        chat_db.solution_artist = '\n'.join(track[1])
        chat_db.guessing_from_who = username
        chat_db.save()

        try:
            with open(file, 'rb') as audio_file:
                await update.effective_message.reply_audio(audio=audio_file, title='Guess the song')
        except Exception as e:
            log(f"[startGuess] reply_audio fallito nella chat {chat_db.title} ({chat_db.id}), provo send_audio", tipo="warning", exc_info=e)
            with open(file, 'rb') as audio_file:
                await context.bot.send_audio(chat_id=update.effective_chat.id, audio=audio_file, title='Guess the song')

        try:
            await mex.delete()
        except Exception:
            pass

        log(f"[startGuess] Quiz inviato nella chat {chat_db.title} ({chat_db.id}) dal profilo '{username}'.")
    except Exception as e:
        log(
            f"[startGuess] Errore imprevisto durante startGuess_task per '{username}' nella chat {chat_db.title} ({chat_db.id})",
            send_with_bot=True,
            tipo="error",
            exc_info=e,
        )
        if mex is not None:
            try:
                await mex.delete()
            except Exception:
                pass
        _cancel_quiz_job(context, chat_db.job_id)
        chat_db.guessing = False
        chat_db.points = False
        chat_db.solution_artist = None
        chat_db.solution_title = None
        chat_db.guessing_from_who = None
        chat_db.job_id = None
        chat_db.save()


async def stopGuess_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_db: Chat = Chat.get_by_id(update.effective_chat.id)

    if not chat_db.guessing:
        await rispondi(update.effective_message, "Non c'è bisogno di stoppare, non è in corso nulla")
        return

    log(f"[stopGuess] Quiz fermato da {update.effective_user.name} ({update.effective_user.id}) nella chat {chat_db.title} ({chat_db.id}).")

    try:
        title = chat_db.solution_title.split('\n')[0]
        artist = chat_db.solution_artist.split('\n')[0]
        await rispondi(update.effective_message, f"Ok, la canzone era \"{title}\" di \"{artist}\" dal profilo di \"{chat_db.guessing_from_who}\". Ora puoi usare /startGuess")
    except Exception:
        pass

    chat_db.guessing = False
    chat_db.points = False
    chat_db.solution_artist = None
    chat_db.solution_title = None
    chat_db.guessing_from_who = None

    _cancel_quiz_job(context, chat_db.job_id)
    chat_db.job_id = None
    chat_db.save()


async def randomGuess_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_db: Chat = Chat.get_by_id(update.effective_chat.id)
    if chat_db.guessing or chat_db.id in _active_quiz_chats:
        await rispondi(update.effective_message, "È già in corso un quiz")
        return

    log(
        f"[randomGuess] Quiz random senza punti richiesto da {update.effective_user.name} "
        f"({update.effective_user.id}) nella chat {chat_db.title} ({chat_db.id})."
    )
    _active_quiz_chats.add(chat_db.id)
    asyncio.create_task(
        sendQuiz(context, chat_db, asyncio.Semaphore(3), award_points=False, notify_on_empty=True)
    )
