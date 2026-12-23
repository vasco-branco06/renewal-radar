# renewal-radar

renewal-radar reads public contracts from Portal BASE and lists the ones that may be due for renewal soon. It helps a small supplier to the State see which public bodies to contact this week, and why.

It does not send anything. It writes files on your computer. You decide what to do with them.

## What it does and for whom

Public bodies in Portugal publish their contracts on Portal BASE. Each contract has a signing date and a deadline in days. From those two values, renewal-radar estimates when the contract will end.

For each contract, renewal-radar works out a window of time before that estimated end. When the window is open, the contracting body may need a new supplier. The tool lists the contracts whose window opens this week.

The tool is for a supplier who wants to find these chances. It does not find contact addresses. It does not write to anyone.

## Requirements

- Python 3.11 or newer. Get it from python.org if you do not have it.
- Nothing else. The tool uses only what comes with Python.

## Get started

Use these steps in order. They work with a fresh copy of the project folder.

1. Get the project folder. Either clone the repository with `git clone`, using the address you were given, or download it as a ZIP file and unzip it.

2. Open a terminal in the project folder. On Windows, open the folder in File Explorer, click in the address bar, type `powershell` and press Enter.

3. Load the data. This downloads five years of data. It can take a while.

   ```
   python3 -m renewal_radar fetch
   ```

   On Windows, use `py -m renewal_radar fetch` instead. The same applies to every command in this guide.

4. Write the list of contracts to act on this week.

   ```
   python3 -m renewal_radar report
   ```

5. Write the list of every contract whose window is open today.

   ```
   python3 -m renewal_radar report --all-open
   ```

6. Write a checklist of 20 real contracts. Use it to check the tool against Portal BASE by hand.

   ```
   python3 -m renewal_radar sample --size 20
   ```

7. Create your settings file. It is a copy of the example settings.

   ```
   cp config.example.toml renewal-radar.toml
   ```

   On Windows, copy the file `config.example.toml` in the same folder and name the copy `renewal-radar.toml`.

8. Open `renewal-radar.toml` in a text editor. Find the section `[sender]`. Replace the example name, company, e-mail and phone with your own. Leave the lines as they are otherwise.

9. Create an empty file named `do-not-contact.txt` in the project folder. Open it in a text editor and write one entity NIF per line. Save it. Leave it empty if you have no entities to exclude.

   ```
   touch do-not-contact.txt
   ```

   On Windows, create the empty file with a text editor and save it with this name.

10. Write an outreach draft for one contract. Replace `CONTRACT_ID` with the id of a contract. You find the id in the first column of the CSV report, in the file `output/report-DATE.csv`. Use the date of your report in place of `DATE`.

    ```
    python3 -m renewal_radar draft CONTRACT_ID
    ```

    The draft is written to `drafts/draft-CONTRACT_ID.txt`. Read it before you use it. The draft is only a text file. Nothing is sent.

## Commands

All commands start with `python3 -m renewal_radar` on Linux and macOS, or `py -m renewal_radar` on Windows.

### fetch

Loads the data into a local database file, `renewal-radar.db`. It downloads five years of data: the contract files and the modification files for each year. The download is about 350 MB. Loading takes one to two minutes once the files are downloaded. The database takes about 1 GB of disk space.

Running `fetch` again does not add the same contracts twice.

Options:

- `--from-dir FOLDER` loads files you already have on disk. The folder must hold the yearly files, named `contratos2022.zip` and `modcontrats2022.json`, and so on for each year.
- `--years 2024 2025` loads only the years you name.
- `--timeout`, `--retries` and `--retry-wait` control what happens when the site is slow or fails.

If a year you asked for is missing, the tool names the missing file and loads nothing.

### report

Writes the contracts to act on, as a web page and as a spreadsheet file.

- Files are written to the folder `output`, named `report-DATE.html` and `report-DATE.csv`.
- The list shows contracts whose window opens between Monday and Sunday of the week of the date.
- `--all-open` lists every contract whose window is open on the date. The files get `-all-open` in their names.
- `--as-of YYYY-MM-DD` sets the date. The default is today.
- `--out FOLDER` writes the files to another folder.

The CSV file uses a semicolon between columns. Excel in Portuguese opens it directly. The first column is `contract_id`.

### draft

Writes an outreach draft for one contract, in European Portuguese, as a plain text file.

- The draft is written to `drafts/draft-CONTRACT_ID.txt`.
- `--to ADDRESS` puts a recipient address in the draft. Without it, the line says `[por preencher]`, which means "to be filled in". The tool never guesses an address.
- `--out FILE` chooses another file name.
- `--force` replaces a draft file that already exists.

The tool refuses to write a draft in these cases:

- Your sender name, company or e-mail is empty in the settings.
- An entity of the contract is on your `do-not-contact.txt` list.
- A do-not-contact file is set in the settings but does not exist, or has a line that is not a NIF.
- A do-not-contact file is set and an entity of the contract has no usable NIF.
- The draft file already exists and `--force` is not used.
- The contract has no estimated end date.
- The contract is not in the database.

### sample

Writes a checklist of real contracts, with every source field from Portal BASE. Use it to compare the tool with the Portal BASE pages by hand.

- The default file is `output/sample-DATE.md`.
- `--size N` sets the number of contracts. The default is 20.
- `--seed NUMBER` picks a different random set. The default is 1.
- `--out FILE` chooses another file name.

Contracts with a hidden supplier are left out of the checklist.

## Settings

The settings live in a TOML file. The tool reads `renewal-radar.toml` in the project folder if it exists. Use `--config FILE` to read another file. The example file `config.example.toml` shows every setting. All values are the defaults, except the example sender and the do-not-contact file, which is off when you have no settings file.

- `[filters]` chooses which contracts count. The defaults are: goods, services and leasing of goods only; a deadline of at least 180 days; a price of at least 10 000 EUR; no closed contracts; no contracts with the status `Em Anulação`. You can filter by CPV code prefix and by NUTS code prefix.
- `[[windows]]` sets the day counts of the action windows. See the next section.
- `[privacy]` turns the hiding of private persons on or off. See Privacy.
- `[sender]` holds your name, company, e-mail and phone. The draft uses them.
- `[draft]` names the do-not-contact file. The example names `do-not-contact.txt`, in the same folder as the settings file.

Public works contracts cannot be added. The tool stops with an error if you try.

The tool stops with a message if the settings file has an unknown key, a wrong value, or windows out of order.

## How dates and windows are calculated

The estimated end date is the signing date plus the deadline in days.

- If a contract was changed by a later modification that gives a deadline above zero, the newest change is used. Its deadline is the new total deadline, not extra days.
- Otherwise the original deadline is used.
- The date is always an estimate. The report says so.
- If the changed deadline is shorter than the original one, the report marks the date as low confidence.

The action window depends on the contract price. The price used is the price at signing.

| Contract price | Window opens | Window closes |
|---|---|---|
| Below 75 000 EUR | 120 days before the estimated end | 60 days before the estimated end |
| From 75 000 EUR to below 130 000 EUR | 180 days before the estimated end | 120 days before the estimated end |
| 130 000 EUR or more | 365 days before the estimated end | 180 days before the estimated end |

The price limits of 75 000 EUR and 130 000 EUR match the goods and services limits of article 20 of the Código dos Contratos Públicos, as changed by Decreto-Lei 177/2026. The text is on [pgdlisboa.pt](https://pgdlisboa.pt/leis/lei_mostra_articulado.php?tabela=leis&nid=4057&pagina=1&ficha=1).

The day counts, 120 and 60, 180 and 120, 365 and 180, are the choice of this project. They are not set by law.

"This week" means the window opens on a day from Monday to Sunday of the week of the date you chose.

## Limits

- The end dates are estimates. They come from the signing date and the deadline in the data, and the real end can be different.
- In the 2024 data, of the closed goods and services contracts with a deadline of 180 days or more, 44% closed within 30 days of the estimate. 35% closed earlier and 21% closed later.
- The data on Portal BASE is published with a delay of about a week. The newest contracts may not be there yet.
- The price is the price at signing. It does not include later changes.
- The tool only sees the years you loaded. A contract from a year you did not load is not in the report.
- Some contracts are under a framework agreement. Only the suppliers of that framework can compete for them. The report marks these contracts.
- Before you send any message, check the opt-out list kept by the DGC for legal persons, under Lei 41/2004. Remove anyone on the list. This is your duty.
- This is not legal advice.
- The tool never sends anything. It writes files only.

## Privacy

Portal BASE lists the supplier of each contract. Some suppliers are natural persons, not companies. By default, renewal-radar hides them. The report and the CSV file show `natural person (hidden)` instead of the name. A draft leaves the supplier out. If a hidden name appears in the object text, the report and the CSV show `[hidden]` in its place, and a draft shows `[nome ocultado]`. The checklist leaves out contracts with a hidden supplier.

A supplier is hidden when:

- its tax number (NIF) starts with 1, 2, 3 or 45, which are the numbers of natural persons (45 is for non-residents); or
- it has no valid NIF that belongs only to organisations (starting with 5, 6 or 98) and the tool does not recognise a company or organisation form in its name, such as Lda, S.A., Unipessoal, a similar foreign form like GmbH, or a word such as Associação, Fundação, Foundation or Cooperativa. The recognised forms are the ones in the tables of the tool, in `renewal_radar/rules.py`.

The rule can make mistakes in both directions. In doubt the name is hidden. A company whose form is not in the tables, or whose form is short and easy to confuse with initials or a surname, is hidden. This is the intended behaviour, not a defect. Short forms that are also surnames or words, such as SA, SE, AS, AB, AG, OU, ACE or SPA, count only with dots (`S.A.`) or after a comma or a dash (`Example, SA`). So `EXAMPLE SA` without a tax number is hidden. Initials with spaces, such as `S. L.`, count only after a comma or a dash. Sole trader forms, such as e.K. or e.U., do not count, because a sole trader is a person.

A natural person shown is a defect. Please report it, without putting the person's name or NIF in the report. A name alone cannot always tell. Without such a NIF, a person whose name contains a recognised form, for example someone registered as `Name, SA` or `Name Lda`, is shown. So read the names before you share a report. About 10% of suppliers have `-` as their NIF in the data.

Only the exact full name is removed from the object text. A shorter or different form of the name can stay, so read the text before you share a report.

Other tax numbers, such as those that start with 7, 8, 90 or 91, and the generic number 999999990, can belong to estates, co-owners or old sole traders. For these the tool looks at the name, as if there were no NIF. So some condominiums, funds and other bodies without a legal form in the name are also shown as `natural person (hidden)`.

To show all suppliers, set this in `renewal-radar.toml`:

```
[privacy]
hide_natural_persons = false
```

Whichever setting you use, check the result yourself before you act on it.

The do-not-contact file lists entity NIFs. A draft is blocked when one of the contracting entities is on the list. Use it for the bodies you must not contact.

## Data source and licence

The data comes from the open data of IMPIC, on dados.gov.pt. The licence is public domain (`other-pd`).

- [Contracts](https://dados.gov.pt/pt/datasets/contratos-publicos-portal-base-impic-contratos-de-2012-a-2026/)
- [Contract modifications](https://dados.gov.pt/pt/datasets/contratos-publicos-portal-base-impic-modificacoes-contratuais-de-2012-a-2026/)

The tool does not scrape base.gov.pt. The links in the report open the contract pages on base.gov.pt.

renewal-radar is free software under the MIT licence. See the file `LICENSE`.

## Tests

The tests use a small made-up data set. They do not need the internet or your data.

```
python3 -m unittest discover -s tests -v
```

On Windows, use `py -m unittest discover -s tests -v`.

The repository includes a GitHub Actions workflow that runs the tests on Windows, macOS and Linux, with Python 3.11 and 3.13.
