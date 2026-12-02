import jsonpickle, os
from threading import Semaphore


semScrittura = Semaphore(1)
sem = Semaphore(1)

def toJSONFile(file: str, obj):
    parent = os.path.dirname(file)
    if parent:
        os.makedirs(parent, exist_ok=True)
    semScrittura.acquire()
    with open(file,"w",encoding="utf8") as f:
        f.write(jsonpickle.encode(obj))
    semScrittura.release()
      
def toJSON(obj):
    return jsonpickle.encode(obj)

def fromJSON(text):
    if text == "":
        return ""
    return jsonpickle.decode(text)

l = 0
def fromJSONFile(file: str, ifFileEmpty = "[]"):
    global l
    
    sem.acquire()
    l+=1
    if l == 1:
        semScrittura.acquire()
    sem.release()
    
    
    if not os.path.exists(file):
        parent = os.path.dirname(file)
        if parent:
            os.makedirs(parent, exist_ok=True)
        open(file,"w",encoding="utf8").close()
    
    with open(file,"r",encoding="utf8") as f:
        text = f.read()
        thing = jsonpickle.decode(text if text != "" else ifFileEmpty)
        
    sem.acquire()
    l-=1
    if l == 0:
        semScrittura.release()
    sem.release()
    
    return thing


_DEFAULT_CONFIG_JSON = '{"db_path":"secret/Database.db","test":true,"enabled_groups":[],"BOT_ADMINS":[]}'


def load_configs():
    if os.path.exists('secret/default_utils.json'):
        with open('secret/default_utils.json', 'r', encoding='utf8') as f:
            fallback = f.read() or _DEFAULT_CONFIG_JSON
    else:
        fallback = _DEFAULT_CONFIG_JSON
    return fromJSONFile('secret/utils.json', ifFileEmpty=fallback)