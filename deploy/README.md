# Deployment notes

Start with the local application and the root README. The classroom binds to loopback port 8766. Configure the Pi Node executable and CLI using `ROOST_PI_NODE` and `ROOST_PI_CLI`; see SETUP_NOTES.md. Keep authentication files, uploaded course material, databases and generated work outside version control.

For remote access, provision your own authenticated private-network proxy. Use a placeholder such as `https://YOUR_DEVICE.YOUR_TAILNET.ts.net` in shared instructions, never a personal deployment address. Do not expose the development server directly to the public Internet.

Other deployment scripts in this directory are optional platform-specific examples, not a verified production deployment. Historical machine-specific acceptance scripts are excluded from this snapshot; application tests remain in `tests/`.
