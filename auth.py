"""Authentication configuration shared by the Pipmcalls API."""

import os
from dotenv import load_dotenv

load_dotenv()

ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "PipmcallsAdmin2024!")
