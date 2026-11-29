# sk_files — SKAI per il file manager

Una barra laterale di [Skorpion OS](https://github.com/Endrx2008/skorpion_os) per il file manager: ogni
finestra di **pcmanfm** ha la colonna SKAI incollata sul lato destro, e la colonna segue la cartella che
apri. Da lì **SKAI** crea, modifica, cerca e riordina i file di quella cartella; puoi anche modificare i
file tu e cercare senza l'AI. *English: [README.md](README.md).*

Funziona con **pcmanfm** e **pcmanfm-qt** (tutti e due leggono le azioni standard dei file manager), su
Debian e Arch.

## Installazione

In Skorpion OS c'è già. Altrove:

```sh
sh install-deps.sh     # PyQt6, requests, pdftotext, pkexec, AT-SPI, xdotool, wmctrl (apt o pacman)
sh install.sh          # tasto destro "SKAI here", voce di menu, avvio all'accesso
```

Poi esci e rientra nella sessione (o avviala subito: `python3 main.py --daemon &`). Su i3 e Hyprland
aggiungi alla loro configurazione la riga che stampa `install.sh`, perché non leggono la cartella di
avvio automatico. `sh install.sh --remove` toglie di nuovo tutto.
Per tutti gli utenti: copia questa cartella in un posto di root (es. `/usr/lib/sk_files`) e da lì esegui
`sudo sh install.sh --system`.

## Parte di pcmanfm

pcmanfm e pcmanfm-qt non possono ospitare da soli un pannello laterale, quindi sk_files parte
all'accesso (`--daemon`) e:

- mostra la barra quando si apre una finestra del file manager e la nasconde quando si chiude l'ultima;
- la incolla al lato destro della finestra che stai usando:
  - **i3** (Lite): la finestra viene divisa, SKAI prende 400 px a destra (finestre fluttuanti: accanto);
  - **Hyprland** (Mantis): il nuovo riquadro va a destra, o SKAI fluttua accanto a una finestra fluttuante;
  - **Cinnamon** e gli altri desktop X11: SKAI segue il bordo della finestra senza un bordo suo, e la
    finestra del file manager viene ristretta se a destra non c'è spazio;
- segue la cartella aperta nel file manager (legge la barra dell'indirizzo dal bus dell'accessibilità,
  AT-SPI). Tasto destro → **SKAI here** e il pulsante **Folder…** funzionano sempre.

Il pulsante **×** nasconde la barra fino alla prossima finestra del file manager o a "SKAI here". A mano:
`python3 main.py CARTELLA`. Gira una sola barra. `SK_FILES_ATTACH=i3|hyprland|x11|none` forza il modo in
cui viene incollata.

## La barra

- **Chat** — chiedi a SKAI a parole: "fai una lista della spesa in spesa.md", "riassumi report.txt in
  riassunto.pdf", "dove ho scritto del budget?", "rinomina le foto in 2026-…".
- **Editor** — apri, modifica e salva file di testo (Ctrl+S), creane di nuovi, **Export PDF**. I PDF e gli
  ODT si aprono come testo in sola lettura. Quello che è aperto nell'editor lo vede anche SKAI.
- **Search** — per nome o per parole dentro i file, in tutte le sottocartelle, senza AI. Doppio clic su un
  risultato per aprirlo.

SKAI sa fare file `.txt`, `.md`, `.pdf`, `.odt`, `.html`, `.csv`, `.json` e ogni altro file di testo. PDF,
ODT e HTML li crea Qt dal Markdown: non serve nessun programma in più. File Word/Excel non li crea.

## Flag

| Flag | Spento (predefinito) / Acceso |
|---|---|
| **Subfolders** | SKAI vede e modifica solo la cartella aperta / anche tutto quello che c'è sotto |
| **Read contents** | (acceso di default) SKAI legge dentro i file / vede solo i nomi |
| **Hidden files** | i nomi che iniziano con `.` sono invisibili a SKAI / visibili |
| **Delete** | SKAI non può cancellare / può, sempre dopo una finestra Sì/No (No è il predefinito) |
| **Web** | niente internet / SKAI può cercare su DuckDuckGo |

Sostituire il contenuto di un file che esiste chiede sempre prima, con il testo vecchio e quello nuovo.

## Cartelle protette

SKAI non le vede e non le modifica finché non premi **Unlock…** e dai la password di root:

- tutto quello che è fuori dalla tua home;
- le cartelle e i file nascosti direttamente nella home (`~/.ssh`, `~/.config`, `~/.local`, `~/.bashrc` …);
- le cartelle con chiavi o password ovunque siano (`.ssh`, `.gnupg`, `keyrings`, `.mozilla` …).

I link vengono seguiti prima del controllo, quindi un link non aggira la regola. Lo sblocco avvia con
`pkexec` un piccolo programma di aiuto come root (una password per la sessione); **Lock again** o la
chiusura della barra lo fermano. Nella sessione deve girare un agente polkit (LXQt e LXDE ce l'hanno; su
i3 o Hyprland va avviato).

## SKAI e la grandezza del modello

sk_files usa l'Ollama locale scritto in `~/.config/skorpion-suite/settings.json` (predefinito
`http://localhost:11434`) e il modello di chat installato con più parametri, come ogni app SKAI. I modelli
si gestiscono con SKAI Manager (Alt + F9). Quanti dati passa al modello dipende dalla sua grandezza:

| Modello | Contesto | Elenco cartella | Testo di un file | Letture prima di agire | Azioni per risposta |
|---|---|---|---|---|---|
| piccolo (< 4B) | 4k | 40 nomi, 1 livello di sottocartelle | 1 500 caratteri | 1 | 2 |
| medio (4–10B) | 8k | 150 nomi, 2 livelli | 6 000 caratteri | 2 | 5 |
| grande (≥ 10B) | 16k | 400 nomi, 4 livelli | 12 000 caratteri | 3 | 10 |

I modelli piccoli ricevono istruzioni brevi con esempi; quelli medi e grandi tutte le azioni e possono
prima leggere, cercare o elencare, poi agire. SKAI risponde con azioni JSON che sk_files controlla ed
esegue da solo; la chat poi mostra cosa è stato fatto davvero e cosa no.

Se SKAI_ Memory è installata (arriva con il pacchetto `sk-notes`) sk_files legge quello che sanno le altre
app SKAI e registra ogni scambio nelle sue note (`plugins/sk_files`).

Le impostazioni (i flag, la larghezza) sono in `~/.config/sk_files/settings.json`, il log in
`~/.cache/sk_files/sk_files.log`.

## File

| File | Cos'è |
|---|---|
| `main.py` | avvio (`--daemon` all'accesso), una sola barra |
| `sk_files/attach.py` | incolla la barra a pcmanfm (i3, Hyprland, X11) |
| `sk_files/follow.py`, `follow_worker.py` | segue la cartella aperta in pcmanfm (AT-SPI) |
| `sk_files/sidebar.py` | la finestra: Chat, Editor, Search, flag, blocco |
| `sk_files/agent.py` | un turno di SKAI: azioni JSON, controlli, giri di lettura |
| `sk_files/prompts.py` | cosa viene detto a SKAI, per grandezza del modello |
| `sk_files/budget.py` | i limiti di ogni grandezza di modello |
| `sk_files/fsops.py` | file: regole, lettura, scrittura (PDF/ODT/HTML), ricerca |
| `sk_files/guard.py`, `root_helper.py` | cartelle protette e programma di aiuto root |
| `sk_files/ollama.py`, `web.py`, `config.py`, `theme.py` | Ollama, DuckDuckGo, impostazioni, colori |
| `integration/`, `install.sh`, `install-deps.sh` | azione tasto destro, voce di menu, avvio automatico, pacchetti |

## Licenza

GPL-3.0-or-later, vedi [LICENSE](LICENSE). © 2026 Enrico Miot (EndrX), fondatore e manutentore di Skorpion OS.
