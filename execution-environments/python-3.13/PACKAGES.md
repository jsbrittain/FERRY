## Installed Packages

Pre-installed packages for data analysis.

| Package | Version |
|---------|---------|
| Python | 3.13.18 |
| numpy | 2.5.5 |
| pandas | 3.1.2 |
| python-dateutil | 4.0.0 |
| tzdata | 2026.6 |

These versions are pinned in the environment's `requirements.txt` and installed
at image build time; the image tag in `manifest.yaml` names the interpreter
version (`3.13.18`) so a rebuild cannot silently change it.

The bundle's `requirements.txt` is **optional**. Without one, the analysis
uses exactly the pinned set above. When present, its packages are installed on
top of the runtime and may upgrade or downgrade these versions.
