proxy_set_header Host $host;
proxy_set_header X-Real-IP $remote_addr;
# Overwrite any client-supplied forwarded chain at the public edge.
proxy_set_header X-Forwarded-For $remote_addr;
proxy_set_header X-Forwarded-Proto $scheme;
proxy_redirect off;
proxy_connect_timeout 10s;
proxy_read_timeout 60s;
proxy_send_timeout 60s;
