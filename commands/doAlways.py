from telegram import Update
from telegram.constants import ChatType
from telegram.ext import ContextTypes

from models.models import Chat, ChatUserPoints, Utente, UtenteFmGuess
from music import format_title
from fuzzywuzzy import fuzz

from datetime import datetime, timedelta

from utils.answerMessage import rispondi
from utils.jsonUtils import load_configs
from utils.log import log

# Questa funzione sarà eseguita prima di tutte le altre e per ogni messaggio che non è un comando
# TODO Spezzettae in diverse funzioni, è troppo lunga
def middleware(next = None):
    async def doAlways(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.effective_chat.type != ChatType.PRIVATE and load_configs()['test']:
            if not update.effective_message.chat_id in load_configs()['enabled_groups']:
                await update.effective_message.chat.leave()
                return
        user = update.effective_user
        message = update.effective_message
        chat = message.chat

       
        if user is not None:
            db_user: Utente = Utente.select().where(Utente.id == user.id).first()
            if db_user is None:
                db_user = Utente.create(id = user.id, username = user.name)
                log(f"Inserito nel DB il seguente utente: {user.name} ({user.id})", True)
            
            if db_user.username != user.name:
                old_name = db_user.username
                db_user.username = user.name
                db_user.save()
                log(f"L'utente {old_name} ha cambiato nome: {user.name} ({user.id})", True)
        
        db_chat: Chat = Chat.select().where(Chat.id == chat.id).first()
        if db_chat is None:
            db_chat = Chat.create(id = chat.id, title = chat.effective_name)
            log(f"Inserita nel DB la seguente chat: {chat.effective_name} ({chat.id})", True)
        
        if db_chat.title != chat.effective_name:
            old_title = db_chat.title
            db_chat.title = chat.effective_name
            db_chat.save()
            log(f"La chat {old_title} ha cambiato titolo: {chat.effective_name} ({chat.id})", True)
        
        if user is not None:
            cup: ChatUserPoints = (
                ChatUserPoints
                .select()
                .where((ChatUserPoints.user == db_user) & (ChatUserPoints.chat == db_chat))
                .first()
            )
            
            if cup is None:
                db_cup = ChatUserPoints.create(user = db_user, chat = db_chat)
                log(f"Creato un record per l'utente: {user.name} ({user.id}) nella chat {chat.effective_name} ({chat.id})", True)
        
        if db_chat.guessing and db_chat.solution_title:
            guess = format_title(update.effective_message.text)

            
            for i,j in zip(db_chat.solution_title.split("\n"),db_chat.solution_artist.split("\n")):
                correct_title, correct_artist = format_title(i, j)
                if correct_title and correct_artist and guess and (fuzz.ratio(correct_title.lower(), guess.lower()) >= 80):
                    points_string = ""
                    if db_chat.points:
                        if db_chat.automatic_quiz: # Se è un quiz di quelli automatici dai 2 se è altrui o 1 se è propria
                            other = db_user.listenbrainz != db_chat.guessing_from_who
                            punti_guadagnati = (2 if other else 1)
                            cup.points += punti_guadagnati
                            points_string = f"Hai ottenuto {punti_guadagnati} punt" + ("i perché il profilo non era tuo" if other else "o perché il profilo era tuo") + "."
                            cup.save()
                        else: # Se è un quiz richiesto dai 1 punto ogni 2 ore per ogni profilo ListenBrainz diverso
                            ufg: UtenteFmGuess = (
                                UtenteFmGuess
                                .select()
                                .where(((UtenteFmGuess.utente == user.id) & (UtenteFmGuess.listenbrainz == str(db_chat.guessing_from_who).lower())))
                                .first()
                            )
                            
                            if ((not ufg) or datetime.now() > (ufg.when + timedelta(hours=2))): # Se sono passate 2 ore puoi assegnare i punti
                                punti_guadagnati = 1
                                
                                if (not ufg):
                                    ufg = UtenteFmGuess()
                                    ufg.utente = cup.user
                                    ufg.listenbrainz = str(db_chat.guessing_from_who).lower()
                                ufg.when = datetime.now()
                                
                                cup.points += punti_guadagnati
                                points_string = f"Hai ottenuto 1 punto perché sono passate 2 ore dall'ultima volta che hai indovinato una canzone da questo profilo"
                                
                                ufg.save()
                                cup.save()
                    else:
                        points_string = ""
                        
                    await rispondi(
                        update.effective_message, 
                        f"{user.name} hai indovinato il titolo della canzone! È \"{correct_title}\" di \"{correct_artist}\" presa dal profilo di \"{db_chat.guessing_from_who}\". " + points_string
                    )
                        
                    
                    db_chat.guessing = False
                    db_chat.points = False
                    
                    db_chat.solution_artist = None
                    db_chat.solution_title = None
                    db_chat.guessing_from_who = None
                    
                    try:
                        [k for k in context.job_queue.jobs() if k.id == db_chat.job_id][0].job.remove()
                    except:
                        pass
                    db_chat.job_id = None
                    
                    db_chat.save()
                    break
        
        if next != None:
            await next(update, context)
            
    return doAlways