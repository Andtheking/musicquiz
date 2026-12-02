import os
from peewee import *
from playhouse.migrate import SqliteMigrator, migrate

# Connettiamo al database SQLite
os.makedirs('secret', exist_ok=True)
db = SqliteDatabase('secret/Database.db')

class BaseModel(Model):
    class Meta:
        database = db
        
class Utente(BaseModel):
    id = IntegerField(primary_key=True)
    username = TextField(null=True)
    admin = BooleanField(default=False)
    listenbrainz = TextField(null=True)
    
class UtenteFmGuess(BaseModel):
    utente = ForeignKeyField(Utente)
    listenbrainz = TextField()
    when = DateTimeField()
    
class Chat(BaseModel):
    id = IntegerField(primary_key=True)
    title = TextField(null=True)
    automatic_quizzes = BooleanField(null=False, default=False)
    
    job_id = IntegerField(null=True)
    guessing = BooleanField(null=False, default=True)
    
    # Assegnazione di punti
    points = BooleanField(default=False) 
    
    automatic_quiz = BooleanField(null=False, default=False)
    guessing_from_who = TextField(null=True)
    solution_title = TextField(null=True)
    solution_artist = TextField(null=True)
    
class ChatUserPoints(BaseModel):
    user = ForeignKeyField(Utente)
    chat = ForeignKeyField(Chat)
    points = IntegerField(null=False, default=0)


# Funziona solo per aggiungere una colonnna o rinominarla
def add_column(tabella: str, colonna: str, tipo: Field):
    migrator = SqliteMigrator(db)
    # Esempio di migrazioni
    with db.atomic():
        # Aggiunta di una colonna
        migrate(
            migrator.add_column(tabella, colonna, tipo)
        )

def alter_column(tabella: str, colonna: str, tipo: Field):
    migrator = SqliteMigrator(db)
    # Esempio di migrazioni
    with db.atomic():
        # Aggiunta di una colonna
        migrate(
            migrator.alter_column_type(tabella, colonna, tipo)
        )
    

# Rimozione di una colonna non è supportata nativamente, ma puoi simulare:
# 1. Creare una nuova tabella senza la colonna.
# 2. Copiare i dati nella nuova tabella.
# 3. Rimuovere la vecchia tabella.

def _migrate_lastfm_to_listenbrainz():
    with db.atomic():
        utente_cols = {row[1] for row in db.execute_sql("PRAGMA table_info(utente)").fetchall()}
        if "lastfm" in utente_cols and "listenbrainz" not in utente_cols:
            db.execute_sql("ALTER TABLE utente RENAME COLUMN lastfm TO listenbrainz")
            db.execute_sql("UPDATE utente SET listenbrainz = NULL")

        ufg_cols = {row[1] for row in db.execute_sql("PRAGMA table_info(utentefmguess)").fetchall()}
        if "lastfm" in ufg_cols and "listenbrainz" not in ufg_cols:
            db.execute_sql("ALTER TABLE utentefmguess RENAME COLUMN lastfm TO listenbrainz")
            db.execute_sql("DELETE FROM utentefmguess")


_migrate_lastfm_to_listenbrainz()
db.create_tables([Utente, UtenteFmGuess, Chat, ChatUserPoints], safe=True)

if __name__ == '__main__':
    # alter_column('chat', 'automatic_quizzes',BooleanField(null=False, default=False))
    # db.create_tables([UtenteFmGuess])
    add_column('chat', 'automatic_quiz', BooleanField(null=False, default=False))