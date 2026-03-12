# main.py
from pathlib import Path
from core.bot import ModoBot
from core import config
from utils.single_instance import SingleInstanceLock
from utils.runtime_logger import log_event, log_exception

def main():
    lock = SingleInstanceLock(Path(__file__).resolve().parent / ".modo-bot.lock")
    if not lock.acquire():
        print("[boot] Une autre instance de modo-bot tourne deja. Ferme-la avant de relancer main.py.")
        log_event("boot_blocked", "Tentative de second lancement bloquee")
        return

    bot = ModoBot()
    token = config.get_discord_token()
    
    if token:
        try:
            log_event("main_start", "Lancement de main.py")
            bot.bootstrap()
            bot.run(token)
        except KeyboardInterrupt:
            print("[main] Bot stopped by user.")
            log_event("main_interrupt", "Arret manuel du bot")
        except Exception as exc:
            log_exception("main_fatal", exc)
            raise
        finally:
            lock.release()
    else:
        log_event("boot_error", "DISCORD_TOKEN absent")
        lock.release()

if __name__ == "__main__":
    main()
