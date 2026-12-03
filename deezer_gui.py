import csv
import json
import re
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
import urllib.error
import urllib.request


def extract_playlist_id(text: str) -> str | None:
    cleaned = text.strip()
    if cleaned.isdigit():
        return cleaned
    match = re.search(r"deezer\.com/(?:[a-z]{2}/)?playlist/(\d+)", cleaned, re.IGNORECASE)
    return match.group(1) if match else None


def fetch_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "DeezerCSVGui/1.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if isinstance(data, dict) and "error" in data:
        err = data["error"]
        msg = err.get("message", "Playlist privée ou introuvable") if isinstance(err, dict) else str(err)
        raise RuntimeError(msg)
    return data


def format_duration(sec) -> str:
    if not isinstance(sec, (int, float)) or sec < 0:
        return ""
    m, s = divmod(int(sec), 60)
    return f"{m:02d}:{s:02d}"


def sanitize_filename(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|]+', "_", name).strip()
    return cleaned or "playlist_deezer"


class DeezerCsvApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Deezer Playlist → CSV")
        self.root.geometry("540x320")
        self.root.resizable(False, False)

        style = ttk.Style()
        style.theme_use("clam")

        container = ttk.Frame(root, padding=20)
        container.pack(fill="both", expand=True)

        ttk.Label(
            container,
            text="Exportateur de playlist Deezer vers CSV",
            font=("Segoe UI", 14, "bold"),
        ).pack(anchor="w")

        ttk.Label(
            container,
            text="Collez l'URL ou l'ID d'une playlist Deezer publique :",
            font=("Segoe UI", 9),
        ).pack(anchor="w", pady=(14, 4))

        self.url_var = tk.StringVar()
        url_entry = ttk.Entry(container, textvariable=self.url_var, font=("Segoe UI", 10))
        url_entry.pack(fill="x")
        url_entry.focus()

        row = ttk.Frame(container)
        row.pack(fill="x", pady=(14, 0))

        ttk.Label(row, text="Séparateur CSV :", font=("Segoe UI", 9)).pack(side="left")
        self.sep_var = tk.StringVar(value=";")
        sep_combo = ttk.Combobox(
            row,
            textvariable=self.sep_var,
            values=[";", ","],
            width=6,
            state="readonly",
        )
        sep_combo.pack(side="left", padx=(8, 0))

        self.export_btn = ttk.Button(
            container,
            text="Exporter en CSV",
            command=self.start_export,
        )
        self.export_btn.pack(fill="x", pady=(18, 10), ipady=5)

        self.progress = ttk.Progressbar(container, mode="indeterminate")
        self.progress.pack(fill="x")

        self.status_var = tk.StringVar(value="Prêt.")
        ttk.Label(
            container,
            textvariable=self.status_var,
            font=("Segoe UI", 9),
            wraplength=500,
        ).pack(anchor="w", pady=(10, 0))

    def set_status(self, msg: str) -> None:
        self.root.after(0, lambda: self.status_var.set(msg))

    def start_export(self) -> None:
        pid = extract_playlist_id(self.url_var.get())
        if not pid:
            messagebox.showerror(
                "Lien invalide",
                "Entrez un lien valide (ex. https://www.deezer.com/fr/playlist/908622995) ou un ID numérique.",
            )
            return

        self.export_btn.state(["disabled"])
        self.progress.start(12)
        self.set_status("Connexion à Deezer...")

        threading.Thread(target=self._worker, args=(pid,), daemon=True).start()

    def _worker(self, pid: str) -> None:
        try:
            playlist = fetch_json(f"https://api.deezer.com/playlist/{pid}")
            title = str(playlist.get("title") or f"playlist_{pid}")
            tracks = []
            page = playlist.get("tracks") or {}

            while isinstance(page, dict) and isinstance(page.get("data"), list):
                tracks.extend(item for item in page["data"] if isinstance(item, dict))
                self.set_status(f"{len(tracks)} morceau(x) récupéré(s)...")
                next_url = page.get("next")
                if not next_url:
                    break
                page = fetch_json(next_url)

            default_name = f"{sanitize_filename(title)}.csv"
            save_path = self._ask_save_file(default_name)
            if not save_path:
                self.set_status("Export annulé.")
                return

            sep = self.sep_var.get()
            fieldnames = [
                "position",
                "titre",
                "artiste",
                "album",
                "duree_mm_ss",
                "duree_sec",
                "isrc",
                "track_id",
                "lien_deezer",
            ]

            with Path(save_path).open("w", newline="", encoding="utf-8-sig") as f:
                writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter=sep)
                writer.writeheader()
                for idx, t in enumerate(tracks, start=1):
                    artist = t.get("artist") if isinstance(t.get("artist"), dict) else {}
                    album = t.get("album") if isinstance(t.get("album"), dict) else {}
                    writer.writerow(
                        {
                            "position": idx,
                            "titre": t.get("title") or "",
                            "artiste": artist.get("name") or "",
                            "album": album.get("title") or "",
                            "duree_mm_ss": format_duration(t.get("duration")),
                            "duree_sec": t.get("duration") if isinstance(t.get("duration"), (int, float)) else "",
                            "isrc": t.get("isrc") or "",
                            "track_id": t.get("id") or "",
                            "lien_deezer": t.get("link") or "",
                        }
                    )

            self.set_status(f"Terminé : {len(tracks)} morceau(x) enregistrés.")
            self.root.after(
                0,
                lambda: messagebox.showinfo("Succès", f"{len(tracks)} morceau(x) exporté(s) vers :\n{save_path}"),
            )
        except Exception as exc:
            self.set_status(f"Erreur : {exc}")
            self.root.after(0, lambda: messagebox.showerror("Erreur", str(exc)))
        finally:
            self.root.after(0, self._finish_ui)

    def _ask_save_file(self, default_name: str) -> str | None:
        result: list[str | None] = [None]
        event = threading.Event()

        def dialog() -> None:
            result[0] = filedialog.asksaveasfilename(
                title="Enregistrer le fichier CSV",
                initialfile=default_name,
                defaultextension=".csv",
                filetypes=[("Fichiers CSV", "*.csv"), ("Tous les fichiers", "*.*")],
            )
            event.set()

        self.root.after(0, dialog)
        event.wait()
        return result[0]

    def _finish_ui(self) -> None:
        self.progress.stop()
        self.export_btn.state(["!disabled"])


def main() -> None:
    root = tk.Tk()
    DeezerCsvApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
