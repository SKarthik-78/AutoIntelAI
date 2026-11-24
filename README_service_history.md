# Past service history for every service centre

`python tools/seed_service_history.py` adds past, already-serviced bookings with full bills for **every** service
centre in the database (all 111 of yours, or the 20 sample ones on a new database).

* Customers are **other people**: invented names and phone numbers that are not in the customers table.
* Each booking has date and time in the last 18 months, the vehicle (BMW / Mercedes-Benz models, respecting a centre's
  brands), one to three jobs, the centre it was done at, and a bill: labour, parts, discount (sometimes), 18 % GST.
* Marked "[HIST]" in the bill notes, so `--remove` deletes only these rows. Real bookings and customers are never touched.

| Command | Effect |
|---|---|
| `python tools/seed_service_history.py` | 8 per centre, last 18 months |
| `... --per-centre 15 --months 24` | more records, further back |
| `... --reset` | delete the [HIST] rows, add them again |
| `... --remove` | delete only the [HIST] rows |
| `... --dry-run` | show totals without changing anything |

A CSV copy with the bill totals is written to `reports/service_history.csv`.
They are sample data: say so in the demo ("sample history for illustration").
