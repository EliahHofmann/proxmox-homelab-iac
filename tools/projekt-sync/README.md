# Projekt-Sync

Haelt die Projektordner auf PC und Laptop mit GitHub und dem T3-Server (t3code) zusammen.

| Geraet | Ordner | Zeitplan |
|---|---|---|
| PC (Windows) | `Documents\Projekte\T3` | Aufgabenplanung `ProjektSync`, alle 2 min |
| Laptop (macOS) | `~/Projekte/T3` | launchd `de.homelab.projekt-sync`, alle 2 min |
| t3code | `~/projekte` | Projekt-Waechter (Ansible-Rolle `t3code`) |

- Neuer Ordner im Sync-Ordner: privates GitHub-Repo, erster Stand gepusht (nach Pruefung auf
  geheime Dateien und Groesse). Danach pusht und pullt man selbst.
- Neues Repo im Konto: wird auf jedem Geraet in den Sync-Ordner geklont, auf t3code auch als
  T3-Projekt angelegt. Lokal geloeschte Ordner werden nicht wieder geholt.
- t3code pullt selbst (nur fast-forward und nur wenn dort nichts offen ist) und pusht seine Commits.
- Alle Git-Transfers sind gedrosselt (250 KB/s runter, 100 KB/s hoch).

Braucht `python3` und die angemeldete GitHub-CLI (`gh auth login`, danach `gh auth setup-git`).
Log: `<Sync-Ordner>/.projekt-sync/log.txt`.
