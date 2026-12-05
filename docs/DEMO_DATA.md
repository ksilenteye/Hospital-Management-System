# Synthetic demo dataset

Run `python -m hms.demo_data` from the HMS_mark2 folder to add synthetic users and workflow records to the database configured by `.env`. The script does not delete or overwrite non-demo records. It creates or refreshes only these demo accounts, all marked in their names/emails as synthetic:

- Doctors: `demo.doctor1@example.test`, `demo.doctor2@example.test`
- Nurses: `demo.nurse1@example.test`, `demo.nurse2@example.test`
- Patients: `demo.patient1@example.test`, `demo.patient2@example.test`, `demo.patient3@example.test`
- The active administrator account already configured for this project is retained. A demo admin is created only if the database has no administrator.

The command prints one shared demo-only password. On repeat runs, use `python -m hms.demo_data --password "<the same password>"` to keep the credentials unchanged. Demo passwords are reset for the demo accounts only.

The script adds one active demo hospital with two departments, three consultation rooms, two wards and five beds; active doctor workplaces and weekday schedules; three upcoming appointments; nurse assignments and tasks; synthetic blood pressure, heart rate, temperature, oxygen saturation and glucose logs; one inpatient admission; and a completed, released synthetic diabetes laboratory result with patient-granted doctor access. It does not generate AI predictions because no trained model artifacts are supplied.

**All demo identities, contact details and readings are fictional.** Do not use the shared demo password outside a private local demonstration. These records are stored in the configured local database and appear alongside other records in the portals.
