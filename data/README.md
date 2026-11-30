# Local Data Directory (`data/`)

This directory is protected by [`.gitignore`](../.gitignore). **Nothing inside `data/` except this `README.md` is tracked by Git.**

## Critical Rules

1. **Keep raw MIMIC-IV data outside this repository.**
   Store your downloaded MIMIC-IV dataset in an external local directory (for example, `C:\Users\<user>\Downloads\mimic-iv-clinical-database-demo-2.2`) and point tools to it via CLI arguments or `CLARA_DATASET_DIR` in your local `.env` file.
2. **Never copy or commit raw dataset files here.**
   `.csv`, `.csv.gz`, `.parquet`, `.sqlite`, `.db`, and `mimic*` paths are globally ignored as a defense-in-depth safeguard.
3. **Local metadata-only audit reports.**
   The Phase 0 audit script (`scripts/inspect_dataset.py`) writes local metadata-only inventory outputs to `data/audit/` by default. Even though these reports contain only structural metadata (never patient records or clinical values), they remain local and untracked under `data/`.
4. **Do not store unencrypted secrets or exported patient records in this folder.**
