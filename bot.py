from telegram import Update
from telegram.ext import Application, ContextTypes, ConversationHandler, MessageHandler, PicklePersistence
from telegram.ext import filters

import re

from commands.admin import addAdmin, removeAdmin
from commands.autoQuiz import switchQuizMode
from commands.doAlways import middleware
from commands.fmuser import setListenBrainzUser
from commands.guess import randomGuess_command, startGuess_command, stopGuess_command
from commands.points import getClassifica, getOtherPoints, getPoints
from config import config

from jobs.initialize import initialize
from jobs.sendQuiz import sendQuizJob
from jobs.send_logs import send_logs_channel
from utils.jsonUtils import load_configs
from utils.log import log

TOKEN = config.TOKEN
CANALE_LOG = config.CANALE_LOG
persistence = PicklePersistence('bot.pkl')

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE): # /start
    await update.message.reply_text(f'Hai avviato il bot, congrats')

async def help(update: Update, context: ContextTypes.DEFAULT_TYPE): # /help
    await update.message.reply_text("""Una volta ogni 2 ore sarà mandata una canzone da un profilo a caso di quelli registrati al bot.
2 punti se si indovina una canzone di un profilo altrui, 1 punto se si indovina una propria canzone.
Il comando /startGuess rimarrà attivo, ma non darà punti.
Puoi anche usare /randomGuess per avviare subito un quiz da un profilo a caso del gruppo (senza punti).

Dopo che l'API di Last.fm è diventata a pagamento, il bot è stato migrato a ListenBrainz.
Per aggiungere i vostri profili dai possibili random /setListenBrainz NomeUtente""")

# Segnala quando il bot crasha, con motivo del crash
async def error(update: Update, context: ContextTypes.DEFAULT_TYPE):
    log(
        f'Update "{update}" caused error "{context.error}"',
        send_with_bot=True,
        tipo="error",
        exc_info=context.error,
    )

def cancel(action: str): 
    async def thing(update: Update, context: ContextTypes.DEFAULT_TYPE):
        await update.effective_message.reply_text(f"Ok, azione \"{action}\" annullata")
        return ConversationHandler.END
    return thing

def message_handler_as_command(command, other=None, strict=True):
    return filters.Regex(re.compile(rf"^[!.\/]{command}(?P<botSignature>@{config.BOT_USERNAME})?{'( ' + other + ')?' if other is not None else ''}{'$' if strict else ''}",re.IGNORECASE))

from datetime import datetime, timedelta

def main():
    # Avvia il bot
    application = Application.builder().token(TOKEN).persistence(persistence).build() 

    handlers = {
        "start": MessageHandler(message_handler_as_command('start'),middleware(start)),
        "help": MessageHandler(message_handler_as_command('help'),middleware(help)),
        "addAdmin": MessageHandler(message_handler_as_command('addAdmin','(?P<candidate>.+)?'), middleware(addAdmin)),
        "removeAdmin": MessageHandler(message_handler_as_command('removeAdmin','(?P<candidate>.+)?'), middleware(removeAdmin)),
        "startGuess": MessageHandler(message_handler_as_command('startGuess','(?P<username>.+)?'), middleware(startGuess_command)),
        "randomGuess": MessageHandler(message_handler_as_command('randomGuess'), middleware(randomGuess_command)),
        "stopGuess": MessageHandler(message_handler_as_command('stopGuess'), middleware(stopGuess_command)),
        "setListenBrainzUser": MessageHandler(message_handler_as_command('setListenBrainz',"(?P<username>.+)?"), middleware(setListenBrainzUser)),
        "setLastFmUser": MessageHandler(message_handler_as_command('setLastFm',"(?P<username>.+)?"), middleware(setListenBrainzUser)),
        "points": MessageHandler(message_handler_as_command('points'), middleware(getPoints)),
        "points2": MessageHandler(message_handler_as_command('points',"(?P<username>.+)?"), middleware(getOtherPoints)),
        "classifica": MessageHandler(message_handler_as_command('classifica'), middleware(getClassifica)),
        "switchAutoQuiz": MessageHandler(message_handler_as_command('switchAutoQuiz'), middleware(switchQuizMode)),
    }
    
    for v in handlers.values():
        application.add_handler(v,0)
    
    application.add_handler(MessageHandler(filters=filters.ALL, callback=middleware()),1)
     
    application.add_error_handler(error)
    
    jq = application.job_queue
    

    if not load_configs()['test']:
        jq.run_repeating(
            callback=send_logs_channel,
            interval=60
        )

    jq.run_once(
        callback = initialize,
        when = 1
    )

    first_quiz = next((datetime.now().replace(hour=h, minute=0, second=0, microsecond=0) for h in [7, 9, 11, 13, 15, 17, 19, 21, 23] if datetime.now() <= datetime.now().replace(hour=h, minute=0, second=0, microsecond=0)), datetime.now().replace(hour=7, minute=0, second=0, microsecond=0) + timedelta(days=1))

    jq.run_repeating(
        callback=sendQuizJob,
        interval=7200,
        first=first_quiz
    )

    log(f"Primo quiz automatico schedulato per: {first_quiz}")
    
    application.run_polling()
    
if __name__ == '__main__':
    main()
