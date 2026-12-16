# Read by gunicorn automatically (start command runs in system/). One process,
# several threads: a slow screen no longer makes every other request wait
# (the chat checks for new messages every few seconds). Memory stays as now.
worker_class = "gthread"
workers = 1
threads = 8
timeout = 120
