import html
from asyncio import sleep

from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from config import LOGQUEUE_PATH, config
from utils.jsonUtils import fromJSONFile, toJSONFile
from utils.log import log


async def send_logs_channel(context: ContextTypes.DEFAULT_TYPE):
    if not config.CANALE_LOG:
        return

    log_queue = fromJSONFile(LOGQUEUE_PATH)
    if len(log_queue) == 0:
        return

    log_count: dict[str, int] = {}
    for entry in log_queue:
        log_count[entry] = log_count.get(entry, 0) + 1

    separator = "\n\n--- Un altro log trovato ---\n\n"
    mex = f"#{context.bot.name.replace('@', '').upper()} LOG RECAP\n\n"

    for entry, count in log_count.items():
        if count > 1:
            mex += f"{entry} (x{count})" + separator
        else:
            mex += entry + separator

    mex = html.escape(mex[:len(mex) - len(separator)], quote=False)

    try:
        while len(mex) > 0:
            chunk = mex[0:4095]  # Diviso per massimo di Telegram
            await context.bot.send_message(config.CANALE_LOG, chunk, parse_mode=ParseMode.HTML)
            mex = mex[4095:]
            if mex:
                await sleep(5)
    except Exception as e:
        log(
            f"[send_logs] Errore durante l'invio dei log al canale {config.CANALE_LOG}",
            only_file=True,
            tipo="error",
            exc_info=e,
        )
        return

    # Svuota la coda e salva su file solo dopo invio riuscito
    toJSONFile(LOGQUEUE_PATH, [])
