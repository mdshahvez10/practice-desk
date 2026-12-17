"""Optional local sample practices. Reads only the supplied synthetic examples."""

import os
import secrets
from pathlib import Path

from . import auth, db


def sample_groups(root, n):
    """The recovery folder is a test pack with two different bill-to parties."""
    folder = next(root.glob(f"{n:02d}_*"))
    files = [p for p in sorted(folder.iterdir()) if p.is_file() and p.suffix.lower()[1:] in db.MIMES]
    if n != 4:
        yield folder.name[3:].replace("_", " "), files
        return
    by_client = {"Juniper Transit": [], "Pine Studio": [], "OCR and recovery": []}
    for p in files:
        if p.name == "03_scanned_invoice.png":
            by_client["Pine Studio"].append(p)
        elif p.name == "01_text_invoice.pdf" or p.name.startswith("timber_invoice_"):
            by_client["Juniper Transit"].append(p)
        else:
            by_client["OCR and recovery"].append(p)
    yield from by_client.items()


def seed():
    db.init()
    root = Path(os.environ.get("DESK_FIXTURES", next(db.ROOT.glob("UBI*Candidate/UBI*"), "missing")))
    if not root.is_dir():
        raise SystemExit("Set DESK_FIXTURES to the directory containing the numbered sample folders.")
    target = db.folder() / "demo-logins.txt"
    if target.exists():
        raise SystemExit("Already seeded. See demo-logins.txt in the data directory.")
    logins = []
    with db.connect(True) as c:
        for firm_name, sets in [("Alder & Co.", [1, 2, 3]), ("Pine Ledger", [4])]:
            firm = db.uid()
            c.execute("INSERT INTO firms(id,name) VALUES(?,?)", (firm, firm_name))
            clients = []
            for n in sets:
                for name, files in sample_groups(root, n):
                    client = db.uid()
                    clients.append(client)
                    c.execute("INSERT INTO clients(id,firm,name) VALUES(?,?,?)", (client, firm, name))
                    for path in files:
                        db.enqueue(c, client, path.name, path.read_bytes())
            accounts = [("owner", "Alex Morgan", [])]
            if len(sets) > 1:
                accounts.extend(
                    [("accountant", "Riya Shah", clients[:2]), ("client", "Mira Patel", clients[:1])]
                )
            for role, name, assigned in accounts:
                address = role + "@" + firm_name.split()[0].lower() + ".example"
                password = secrets.token_urlsafe(15)
                auth.new_user(c, firm, name, address, auth.password(password), role, assigned)
                logins.append(f"{firm_name}   {role}   {address}   {password}")
    target.write_text("\n".join(logins) + "\n", encoding="utf8")
    print("Seeded two practices. Local credentials are stored in the data directory, demo-logins.txt.")


if __name__ == "__main__":
    seed()
