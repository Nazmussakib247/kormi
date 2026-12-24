import os

import uvicorn

from app.main import create_app

if __name__ == "__main__":
    # Hosts such as Render set PORT and need the app to listen on every address.
    port = os.environ.get("PORT")
    uvicorn.run(create_app(), host="0.0.0.0" if port else "127.0.0.1", port=int(port or 8000))
