# API Configuration
# Copy this file to config.py and fill in your credentials

# -- LanZou Cloud (蓝奏云) --
# Login cookie from browser DevTools -> Application -> Cookies
# Format: "ylogin=12345; phpdisk_info=xxxxxxx"
LANZOU_COOKIE = ""
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/146.0.0.0 Safari/537.36"
)

# -- Mediy Quick Upload (up.mediy.cn) --
# Guest mode: no credential needed for upload
# Admin cookie (optional, for file management): "admin=xxxxx"
MEDIY_ADMIN_COOKIE = ""
MEDIY_BASE_URL = "https://up.mediy.cn"
