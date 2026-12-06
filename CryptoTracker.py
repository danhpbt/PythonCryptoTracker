import json
import sqlite3
import threading
import tkinter as tk
from tkinter import messagebox, ttk
import urllib.error
import urllib.parse
import urllib.request

DB_NAME = "crypto_portfolio.db"
COINGECKO_URL = "https://api.coingecko.com/api/v3/simple/price"

# 10 popular coins mapped to (Display Name, CoinGecko ID)
POPULAR_COINS: list[tuple[str, str]] = [
    ("Bitcoin (BTC)", "bitcoin"),
    ("Ethereum (ETH)", "ethereum"),
    ("Solana (SOL)", "solana"),
    ("BNB (BNB)", "binancecoin"),
    ("XRP (XRP)", "ripple"),
    ("Cardano (ADA)", "cardano"),
    ("Dogecoin (DOGE)", "dogecoin"),
    ("Avalanche (AVAX)", "avalanche-2"),
    ("Polkadot (DOT)", "polkadot"),
    ("Chainlink (LINK)", "chainlink"),
]


class CryptoPortfolioApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Crypto Portfolio Tracker")
        self.root.geometry("830x480")
        self.root.resizable(False, False)

        self.conn = sqlite3.connect(DB_NAME)
        self.prices: dict[str, dict[str, float]] = {}
        self.is_fetching = False

        self.init_db()
        self.build_ui()
        self.refresh_table()
        self.refresh_prices()

    def init_db(self):
        with self.conn:
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS Portfolio (
                    coin_id TEXT PRIMARY KEY,
                    coin_label TEXT NOT NULL,
                    amount REAL NOT NULL CHECK (amount > 0)
                );
                """
            )

    def build_ui(self):
        main = ttk.Frame(self.root, padding=14)
        main.grid(row=0, column=0, sticky="nsew")
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)
        main.columnconfigure(0, weight=1)
        main.rowconfigure(2, weight=1)

        # --- Top Form: Add / Update Coin ---
        form = ttk.LabelFrame(main, text="Manage Coin Holding", padding=12)
        form.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        form.columnconfigure(1, weight=1)
        form.columnconfigure(3, weight=1)

        ttk.Label(form, text="Coin:").grid(row=0, column=0, sticky="w", padx=(0, 8), pady=4)
        self.coin_var = tk.StringVar()
        self.coin_combo = ttk.Combobox(
            form,
            textvariable=self.coin_var,
            values=[label for label, _ in POPULAR_COINS],
            state="readonly",
            width=26,
        )
        self.coin_combo.grid(row=0, column=1, sticky="ew", padx=(0, 16), pady=4)
        self.coin_combo.current(0)

        ttk.Label(form, text="Amount:").grid(row=0, column=2, sticky="w", padx=(0, 8), pady=4)
        self.amount_var = tk.StringVar()
        self.amount_entry = ttk.Entry(form, textvariable=self.amount_var, width=20)
        self.amount_entry.grid(row=0, column=3, sticky="ew", pady=4)

        # --- Action Buttons ---
        actions = ttk.Frame(main)
        actions.grid(row=1, column=0, sticky="ew", pady=(0, 10))

        self.add_btn = ttk.Button(actions, text="Add Coin", command=self.add_coin)
        self.add_btn.grid(row=0, column=0, padx=(0, 8))

        self.update_btn = ttk.Button(actions, text="Update Coin", command=self.update_coin)
        self.update_btn.grid(row=0, column=1, padx=(0, 8))

        self.delete_btn = ttk.Button(actions, text="Delete Coin", command=self.delete_coin)
        self.delete_btn.grid(row=0, column=2, padx=(0, 8))

        self.clear_btn = ttk.Button(actions, text="Clear", command=self.clear_inputs)
        self.clear_btn.grid(row=0, column=3, padx=(0, 8))

        self.refresh_btn = ttk.Button(actions, text="Refresh Prices", command=self.refresh_prices)
        self.refresh_btn.grid(row=0, column=4, padx=(0, 16))

        self.status_var = tk.StringVar(value="Ready")
        ttk.Label(actions, textvariable=self.status_var).grid(row=0, column=5, sticky="w")

        # --- Portfolio Table ---
        table_frame = ttk.LabelFrame(main, text="Portfolio Holdings", padding=8)
        table_frame.grid(row=2, column=0, sticky="nsew")
        table_frame.columnconfigure(0, weight=1)
        table_frame.rowconfigure(0, weight=1)

        #columns = ("coin", "coin_id", "amount", "price_usd", "change_24h", "value_usd")
        columns = ("coin", "amount", "price_usd", "change_24h", "value_usd")
        self.tree = ttk.Treeview(table_frame, columns=columns, show="headings", selectmode="browse")

        col_specs = {
            "coin": ("Coin", 190, "w"),
            #"coin_id": ("CoinGecko ID", 130, "w"),
            "amount": ("Amount", 120, "e"),
            "price_usd": ("Price (USD)", 140, "e"),
            "change_24h": ("24h Change", 120, "e"),
            "value_usd": ("Value (USD)", 160, "e"),
        }
        for col, (heading, width, anchor) in col_specs.items():
            self.tree.heading(col, text=heading)
            self.tree.column(col, width=width, anchor=anchor)

        scrollbar = ttk.Scrollbar(table_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.tree.bind("<<TreeviewSelect>>", self.on_row_select)

        # --- Footer: Total Assets in USD ---
        footer = ttk.Frame(main)
        footer.grid(row=3, column=0, sticky="ew", pady=(10, 0))
        footer.columnconfigure(0, weight=1)

        self.total_var = tk.StringVar(value="Total Assets: $0.00 USD")
        ttk.Label(footer, textvariable=self.total_var, font=("TkDefaultFont", 12, "bold")).grid(
            row=0, column=0, sticky="w"
        )

    def label_to_id(self, label: str) -> str | None:
        for display, coin_id in POPULAR_COINS:
            if display == label:
                return coin_id
        return None

    def id_to_label(self, coin_id: str) -> str:
        for display, cid in POPULAR_COINS:
            if cid == coin_id:
                return display
        return coin_id

    def validate_form(self) -> tuple[str, str, float] | None:
        label = self.coin_var.get().strip()
        coin_id = self.label_to_id(label)
        if not coin_id:
            messagebox.showwarning("Invalid Coin", "Please select a valid coin from the 10 supported coins.")
            self.coin_combo.focus_set()
            return None

        raw_amount = self.amount_var.get().strip()
        if not raw_amount:
            messagebox.showwarning("Invalid Amount", "Please enter a coin amount.")
            self.amount_entry.focus_set()
            return None

        try:
            amount = float(raw_amount)
        except ValueError:
            messagebox.showwarning("Invalid Amount", "Amount must be a valid number.")
            self.amount_entry.focus_set()
            return None

        if amount <= 0 or amount != amount:  # excludes <= 0 and NaN
            messagebox.showwarning("Invalid Amount", "Amount must be greater than 0.")
            self.amount_entry.focus_set()
            return None

        return coin_id, label, amount

    def add_coin(self):
        validated = self.validate_form()
        if validated is None:
            return
        coin_id, label, amount = validated

        existing = self.conn.execute(
            "SELECT amount FROM Portfolio WHERE coin_id = ?;",
            (coin_id,),
        ).fetchone()
        if existing is not None:
            messagebox.showwarning(
                "Coin Already Exists",
                f"{label} is already in your portfolio. Use 'Update Coin' to change its amount.",
            )
            return

        with self.conn:
            self.conn.execute(
                "INSERT INTO Portfolio (coin_id, coin_label, amount) VALUES (?, ?, ?);",
                (coin_id, label, amount),
            )

        self.clear_inputs()
        self.refresh_table()
        self.refresh_prices()

    def update_coin(self):
        validated = self.validate_form()
        if validated is None:
            return
        coin_id, label, amount = validated

        with self.conn:
            cur = self.conn.execute(
                "UPDATE Portfolio SET amount = ? WHERE coin_id = ?;",
                (amount, coin_id),
            )
            if cur.rowcount == 0:
                messagebox.showinfo(
                    "Not Found",
                    f"{label} is not in your portfolio yet. Use 'Add Coin' to insert it.",
                )
                return

        self.refresh_table()
        self.refresh_prices()

    def delete_coin(self):
        selected = self.tree.selection()
        coin_id: str | None = None

        if selected:
            values = self.tree.item(selected[0], "values")
            if values:
                coin_id = str(values[1])
        else:
            coin_id = self.label_to_id(self.coin_var.get().strip())

        if not coin_id:
            messagebox.showinfo("No Selection", "Select a row in the table or choose a coin to delete.")
            return

        label = self.id_to_label(coin_id)
        confirm = messagebox.askyesno("Confirm Delete", f"Remove {label} from your portfolio?")
        if not confirm:
            return

        with self.conn:
            cur = self.conn.execute("DELETE FROM Portfolio WHERE coin_id = ?;", (coin_id,))
            if cur.rowcount == 0:
                messagebox.showinfo("Not Found", f"{label} was not found in your portfolio.")
                return

        self.clear_inputs()
        self.refresh_table()

    def clear_inputs(self):
        self.coin_combo.current(0)
        self.amount_var.set("")
        self.tree.selection_remove(self.tree.selection())
        self.amount_entry.focus_set()

    def on_row_select(self, _event: tk.Event):  # type: ignore[type-arg]
        selected = self.tree.selection()
        if not selected:
            return
        values = self.tree.item(selected[0], "values")
        if not values:
            return
        #label, _coin_id, amount = values[0], values[1], values[2]
        label, amount = values[0], values[1]
        if label in self.coin_combo["values"]:
            self.coin_var.set(label)
        self.amount_var.set(str(amount))

    def refresh_table(self):
        for item in self.tree.get_children():
            self.tree.delete(item)

        rows = self.conn.execute(
            "SELECT coin_id, coin_label, amount FROM Portfolio ORDER BY coin_label ASC;"
        ).fetchall()

        total_usd = 0.0
        for coin_id, label, amount in rows:
            amount_val = float(amount)
            price_info = self.prices.get(coin_id)
            if price_info is not None:
                price_usd = price_info.get("usd", 0.0)
                change_24h = price_info.get("usd_24h_change", 0.0)
                value_usd = amount_val * price_usd
                total_usd += value_usd
                price_str = f"${price_usd:,.4f}" if price_usd < 1 else f"${price_usd:,.2f}"
                change_str = f"{change_24h:+.2f}%"
                value_str = f"${value_usd:,.2f}"
            else:
                price_str = "-"
                change_str = "-"
                value_str = "-"

            self.tree.insert(
                "",
                "end",
                #values=(label, coin_id, f"{amount_val:g}", price_str, change_str, value_str),
                values=(label, f"{amount_val:g}", price_str, change_str, value_str),
            )

        self.total_var.set(f"Total Assets: ${total_usd:,.2f} USD")

    def refresh_prices(self):
        if self.is_fetching:
            return
        self.is_fetching = True
        self.status_var.set("Fetching CoinGecko prices...")
        threading.Thread(target=self.fetch_prices_worker, daemon=True).start()

    def fetch_prices_worker(self):
        ids = ",".join(coin_id for _, coin_id in POPULAR_COINS)
        query = urllib.parse.urlencode(
            {
                "ids": ids,
                "vs_currencies": "usd",
                "include_24hr_change": "true",
            }
        )
        url = f"{COINGECKO_URL}?{query}"

        try:
            req = urllib.request.Request(
                url,
                headers={"Accept": "application/json", "User-Agent": "Mozilla/5.0"},
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            self.root.after(0, self.on_fetch_error, str(exc))
            return

        self.root.after(0, self.on_fetch_success, data)

    def on_fetch_success(self, data: dict):
        self.is_fetching = False
        parsed: dict[str, dict[str, float]] = {}
        for _, coin_id in POPULAR_COINS:
            entry = data.get(coin_id)
            if isinstance(entry, dict) and "usd" in entry:
                parsed[coin_id] = {
                    "usd": float(entry["usd"]),
                    "usd_24h_change": float(entry.get("usd_24h_change") or 0.0),
                }
        self.prices = parsed
        self.refresh_table()
        self.status_var.set("Prices updated (USD)")

    def on_fetch_error(self, error_msg: str):
        self.is_fetching = False
        self.status_var.set("Price update failed")
        messagebox.showwarning(
            "CoinGecko API Notice",
            f"Could not fetch live prices right now:\n{error_msg}\n\nSaved holdings remain intact.",
        )

    def close(self):
        self.conn.close()
        self.root.destroy()


def main():
    root = tk.Tk()
    app = CryptoPortfolioApp(root)
    root.protocol("WM_DELETE_WINDOW", app.close)
    root.mainloop()


if __name__ == "__main__":
    main()
