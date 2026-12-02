import inspect
import logging
import os
import threading
import traceback
from datetime import datetime

from config import LOGQUEUE_PATH, LOG_PATH, config
from utils.jsonUtils import fromJSONFile, toJSONFile

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_THIS_FILE = os.path.abspath(__file__)
_file_lock = threading.Lock()

_LEVEL_MAP = {
    "debug": (logging.DEBUG, "DEBUG"),
    "info": (logging.INFO, "INFO"),
    "warn": (logging.WARNING, "WARNING"),
    "warning": (logging.WARNING, "WARNING"),
    "err": (logging.ERROR, "ERROR"),
    "error": (logging.ERROR, "ERROR"),
    "errore": (logging.ERROR, "ERROR"),
}


def _resolve_log_level(level_name: str | None) -> int:
    if not level_name:
        return logging.INFO
    return getattr(logging, level_name.strip().upper(), logging.INFO)


logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logging.getLogger().setLevel(logging.WARNING)

logger = logging.getLogger("musicquiz")
logger.setLevel(_resolve_log_level(os.getenv("LOG_LEVEL")))


def _get_caller() -> str:
    for frame_info in inspect.stack()[2:]:
        filename = os.path.abspath(frame_info.filename)
        if filename == _THIS_FILE:
            continue
        try:
            rel_path = os.path.relpath(filename, _PROJECT_ROOT)
        except ValueError:
            rel_path = filename
        return f"{rel_path}:{frame_info.lineno}"
    return "unknown"


def _format_traceback(exc_info: bool | BaseException | None) -> str:
    if isinstance(exc_info, BaseException):
        return "".join(
            traceback.format_exception(type(exc_info), exc_info, exc_info.__traceback__)
        ).rstrip()
    if exc_info is True:
        tb = traceback.format_exc().rstrip()
        return "" if tb == "NoneType: None" else tb
    return ""


def _format_exception_summary(exc: BaseException) -> str:
    parts = []
    seen = set()
    cur: BaseException | None = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        msg = str(cur).strip()
        parts.append(f"{type(cur).__name__}: {msg}" if msg else type(cur).__name__)
        cur = cur.__cause__ or cur.__context__
    return " <- ".join(parts)


def log(
    message: str,
    send_with_bot: bool = False,
    tipo: str = "info",
    only_file: bool = False,
    exc_info: bool | BaseException | None = None,
):
    now = datetime.now()
    level, level_label = _LEVEL_MAP.get(str(tipo).strip().lower(), (logging.INFO, "INFO"))
    if not logger.isEnabledFor(level):
        return
    caller = _get_caller()
    tb_text = _format_traceback(exc_info)

    if not only_file:
        console_msg = f"[{caller}] {message}"
        logger.log(level, console_msg, exc_info=exc_info if exc_info else None)

    message_for_file = (
        f"[{now.strftime('%Y-%m-%d %H:%M:%S')}] [{level_label}] [{caller}] {message}\n"
    )
    if tb_text:
        message_for_file += tb_text + "\n"

    if send_with_bot and config.CANALE_LOG is not None:
        message_for_bot = f"[{caller}] {message}"
        if isinstance(exc_info, BaseException):
            message_for_bot += "\n" + _format_exception_summary(exc_info)
        log_queue = fromJSONFile(LOGQUEUE_PATH)
        log_queue.append(f"#{level_label}\n" + message_for_bot)
        toJSONFile(LOGQUEUE_PATH, log_queue)

    log_dir = os.path.dirname(LOG_PATH)
    if log_dir:
        os.makedirs(log_dir, exist_ok=True)

    with _file_lock:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(message_for_file)
