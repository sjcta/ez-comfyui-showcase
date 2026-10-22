# Selected Qwen3.8 secondary

Selected after the 2026-09-13 controlled comparison: Unsloth Qwen3.8-27B NVFP4 + SGLang0.5.19 + FlashInfer full attention + MTP3. Mamba usesTriton, visionSDPA, context65536, concurrency1. Full measurements and limits: `artifacts/dgx_qwen_unsloth/20260913/RESULTS.md`.

DGX installation: `/home/sjcta/.config/qwen-selected`. The existing systemd unit ID and Docker container name retain `qwen38-uncensored` for lifecycle compatibility, but the served weights are Unsloth, not the old uncensored GGUF. API alias stays`qwen38`, port8009 and existing API credential stay compatible. The profile display name/notes identify the actual weights. Qwen3.6 on8000 remains the active primary profile.

`command.json` is secret-free and pins the engine digest and verified sharded weights. `entrypoint.py` reads the original credential file inside the container and redacts it from logs. `healthcheck.py` authenticates without embedding the credential in Docker metadata. `start_selected.py` refuses duplicate/occupied servers or busy generation queues, requires60GiB available before load, and stops only this secondary below20GiB available. Restart remains disabled to prevent pressure loops; the unit's pre-existing enabled state is retained.

Rollback: stop`qwen38-uncensored-8009.service`, restore its saved unit from`/home/sjcta/benchmarks/qwen38-unsloth-nvfp4/20260913/rollback/`, reload systemd, and use the unchanged original launcher`/home/sjcta/bin/start_qwen38_uncensored_8009.sh`. Old GGUF and all tested weights are retained. Restore the profile's public metadata from the local artifact rollback record if rolling back. Original launcher did not enableMTP; restoring it restores exactly the old runtime, not the new benchmark configuration.
