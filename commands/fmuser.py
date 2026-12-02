from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from config import *
from models.models import Utente
from utils.answerMessage import rispondi
from utils.log import log


async def setLastFmUser(update: Update, context: ContextTypes.DEFAULT_TYPE):
    groups = context.match.groupdict()
    username = (groups.get('username') or "").strip()
    if not username:
        await rispondi(update.effective_message, "Il comando è `/setLastFm <username_lastfm>`.", parse_mode=ParseMode.MARKDOWN)
        return

    dbU: Utente = Utente.get_by_id(update.effective_user.id)
    old_username = dbU.lastfm
    dbU.lastfm = username
    dbU.save()

    log(
        f"[Last.fm] Utente {update.effective_user.name} ({update.effective_user.id}) "
        f"ha impostato il profilo Last.fm: '{username}' (precedente: '{old_username}').",
        send_with_bot=True,
    )
    await rispondi(
        update.effective_message,
        f"Hai impostato correttamente \"{username}\" come profilo LastFM (Se hai sbagliato profilo, il bot ignorerà il tuo profilo nell'inoltro dei quiz)",
    )
