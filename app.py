"""E-Library / Digital Library - entry point.

Run:
    python app.py
or with the Flask CLI:
    flask --app app run --debug
"""

from library import create_app
import os

app = create_app()

if __name__ == "__main__":
    # 0.0.0.0 exposes the app on your Wi-Fi/LAN so phones and other laptops can
    # open http://<your-pc-ip>:5000. For the public internet, deploy with Docker
    # (see Dockerfile / render.yaml) - the Flask dev server is not for production.
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=True)
