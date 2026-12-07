import asyncio
from datetime import datetime

from peewee import fn
from telegram import Message
from telegram.ext import ContextTypes

from config import *
from models.models import Chat, ChatUserPoints, Utente
from music import fetch_quiz_track
from utils.log import log

_active_quiz_chats: set[int] = set()
_MAX_PROFILE_ATTEMPTS = 10


async def _delete_message_safe(mex: Message | None) -> None:
    if mex is None:
        return
    try:
        await mex.delete()
    except Exception:
        pass


async def sendQuizJob(context: ContextTypes.DEFAULT_TYPE):
    if datetime.now().hour < 7:
        log("[AutoQuiz] Job saltato (fascia oraria < 07:00).", tipo="debug")
        return

    s = asyncio.Semaphore(3)
    eligible_chats = [
        chat for chat in Chat.select()
        if chat.automatic_quizzes and not chat.guessing and chat.id not in _active_quiz_chats
    ]
    log(f"[AutoQuiz] Avvio job automatico: {len(eligible_chats)} chat idonee.")

    for chat in eligible_chats:
        _active_quiz_chats.add(chat.id)
        asyncio.create_task(sendQuiz(context, chat, s))


async def sendQuiz(
    context: ContextTypes.DEFAULT_TYPE,
    chat: Chat,
    sem: asyncio.Semaphore,
    award_points: bool = True,
    notify_on_empty: bool = False,
):
    ok = False
    mex: Message | None = None
    wrong: list[int] = []
    r = None
    chat_user: Utente | None = None
    attempts = 0

    try:
        while not ok and attempts < _MAX_PROFILE_ATTEMPTS:
            attempts += 1
            chat_user = (
                Utente
                .select()
                .join(ChatUserPoints)
                .where(
                    (Utente.listenbrainz.is_null(False))
                    & (Utente.listenbrainz != "")
                    & (ChatUserPoints.chat == chat)
                    & (Utente.id.not_in(wrong))
                )
                .order_by(fn.RANDOM())
                .limit(1)
                .get_or_none()
            )

            if chat_user is None:
                log(
                    f"[AutoQuiz] Nessun profilo ListenBrainz valido disponibile per la chat {chat.title} ({chat.id}) "
                    f"(profili falliti in questo giro: {len(wrong)}).",
                    tipo="warning",
                )
                break

            log(
                f"[AutoQuiz] Chat {chat.title} ({chat.id}) [tentativo {attempts}/{_MAX_PROFILE_ATTEMPTS}]: "
                f"fetch per utente {chat_user.username} ({chat_user.id}), profilo ListenBrainz '{chat_user.listenbrainz}'."
            )

            async with sem:
                if mex is None:
                    mex = await context.bot.send_message(chat_id=chat.id, text="⏳")
                r, error_reason = await fetch_quiz_track(chat_user.listenbrainz)

                if r is None:
                    log(
                        f"[AutoQuiz] Fetch fallito per profilo '{chat_user.listenbrainz}' "
                        f"(utente {chat_user.username}, chat {chat.title} ({chat.id})): {error_reason}. Escluso da questo giro.",
                        tipo="warning",
                    )
                    wrong.append(chat_user.id)
                else:
                    ok = True
                    chat.guessing = True
                    chat.save()

        await _delete_message_safe(mex)
        mex = None

        if not ok or r is None or chat_user is None:
            if attempts >= _MAX_PROFILE_ATTEMPTS and not ok:
                log(
                    f"[AutoQuiz] Raggiunto il limite massimo di tentativi ({_MAX_PROFILE_ATTEMPTS}) "
                    f"per la chat {chat.title} ({chat.id}). Quiz annullato.",
                    tipo="warning",
                )
            chat.guessing = False
            chat.save()
            if notify_on_empty:
                try:
                    await context.bot.send_message(
                        chat_id=chat.id,
                        text="Non ho trovato nessun profilo ListenBrainz valido tra i membri di questo gruppo.",
                    )
                except Exception:
                    pass
            return

        track, file = r

        sent = False
        for attempt in range(1, 4):
            try:
                async with sem:
                    with open(file, 'rb') as audio_file:
                        await context.bot.send_audio(chat_id=chat.id, audio=audio_file, title='Guess the song')
                sent = True
                break
            except Exception as e:
                log(
                    f"[AutoQuiz] Invio audio fallito (tentativo {attempt}/3) per chat {chat.title} ({chat.id})",
                    tipo="error",
                    exc_info=e,
                )

        if not sent:
            chat.guessing = False
            chat.points = False
            chat.save()
            return

        chat.points = award_points
        chat.solution_title = '\n'.join(track[0])
        chat.solution_artist = '\n'.join(track[1])
        chat.guessing_from_who = chat_user.listenbrainz
        chat.job_id = context.job_queue.run_once(callback=time_limit, when=10*60, chat_id=chat.id, data=chat.id).job.id

        async with sem:
            chat.save()

        log(
            f"[AutoQuiz] Quiz inviato nella chat {chat.title} ({chat.id}) dal profilo '{chat_user.listenbrainz}'."
        )
    except Exception as e:
        log(
            f"[AutoQuiz] Errore imprevisto in sendQuiz per la chat {chat.title} ({chat.id})",
            send_with_bot=True,
            tipo="error",
            exc_info=e,
        )
        await _delete_message_safe(mex)
        chat.guessing = False
        chat.points = False
        chat.save()
    finally:
        _active_quiz_chats.discard(chat.id)


async def time_limit(context: ContextTypes.DEFAULT_TYPE):
    db_chat: Chat = Chat.get_by_id(context.job.data)

    canzone = db_chat.solution_title or "?"
    artista = db_chat.solution_artist or "?"
    profilo = db_chat.guessing_from_who or "?"

    db_chat.guessing = False
    db_chat.solution_artist = None
    db_chat.solution_title = None
    db_chat.guessing_from_who = None
    db_chat.points = False
    db_chat.save()

    log(f"[Quiz] Tempo scaduto nella chat {db_chat.title} ({db_chat.id}) per profilo '{profilo}'.")

    await context.bot.send_message(
        chat_id=context.job.data,
        text="Tempo scaduto per indovinare la canzone! Era {canzone} di {artista} dal profilo di {profilo}.".format(
            canzone=canzone.split("\n")[0],
            artista=artista.split("\n")[0],
            profilo=profilo,
        ),
    )
