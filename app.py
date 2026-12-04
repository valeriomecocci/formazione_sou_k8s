import os
from flask import Flask

app = Flask(__name__)

@app.route("/")
def hello():
    #legge la variabile d'ambiente MESSAGE; se non c'è, usa il default
    return os.environ.get("MESSAGE", "hello world v3 - config maps & secrets")

@app.route("/config")
def config():
    #legge un file a ogni richiesta: servirà per vedere gli aggiornamenti dal vivo
    try:
        with open("/etc/flask/message_file.txt") as f:
            return f.read()
    except FileNotFoundError:
        return "nessun file di configurazione"

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
    #host='0.0.0.0' accetta connessioni da qualsiasi ip
    #port=5000 porta su cui il server rimane in ascolto
