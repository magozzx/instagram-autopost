#!/bin/sh
# Server install (Debian/Ubuntu; other distros: install python3 + ffmpeg by hand).
# Idempotent: running it again updates the code and keeps config, token and state.
#
#   sudo sh deploy/install.sh
#
# Creates:
#   user  igpost (no login)          code   /opt/igpost
#   conf  /etc/igpost/config.json    token  /etc/igpost/token (600, owned by igpost)
#   state /var/lib/igpost            inbox  /srv/igpost/inbox
#   public temp folder /var/www/igpost-tmp (served by your web server, see deploy/nginx.conf)
set -eu

SRC=$(cd "$(dirname "$0")/.." && pwd)
WEB_USER=${WEB_USER:-www-data}

if [ "$(id -u)" != "0" ]; then echo "run with sudo"; exit 1; fi

if command -v apt-get >/dev/null 2>&1; then
  command -v python3 >/dev/null 2>&1 || apt-get install -y python3
  command -v ffmpeg  >/dev/null 2>&1 || apt-get install -y ffmpeg
fi

id igpost >/dev/null 2>&1 || useradd --system --home /var/lib/igpost --shell /usr/sbin/nologin igpost

install -d -m 755 /opt/igpost
rm -rf /opt/igpost/igpost
cp -r "$SRC/igpost" /opt/igpost/
find /opt/igpost -name __pycache__ -prune -exec rm -rf {} +
chown -R root:root /opt/igpost

install -d -m 750 -o igpost -g igpost /etc/igpost
install -d -m 750 -o igpost -g igpost /var/lib/igpost
install -d -m 2775 -o igpost -g igpost /srv/igpost /srv/igpost/inbox
# public folder: igpost writes, the web server reads; no directory listing (see nginx.conf)
install -d -m 755 -o igpost -g "$WEB_USER" /var/www/igpost-tmp 2>/dev/null || install -d -m 755 -o igpost /var/www/igpost-tmp

if [ ! -f /etc/igpost/config.json ]; then
  install -m 640 -o igpost -g igpost "$SRC/examples/config.example.json" /etc/igpost/config.json
  echo "edit /etc/igpost/config.json (public_url at least)"
fi
if [ -f /etc/igpost/token ]; then chown igpost:igpost /etc/igpost/token; chmod 600 /etc/igpost/token; fi

cat > /usr/local/bin/igpost <<'EOF'
#!/bin/sh
# wrapper: always runs as the igpost user, so the token file stays private
if [ "$(id -un)" = "igpost" ]; then
  exec env PYTHONPATH=/opt/igpost IGPOST_CONFIG=/etc/igpost/config.json python3 -m igpost "$@"
fi
exec sudo -u igpost env PYTHONPATH=/opt/igpost IGPOST_CONFIG=/etc/igpost/config.json python3 -m igpost "$@"
EOF
chmod 755 /usr/local/bin/igpost

sudo -u igpost env PYTHONPATH=/opt/igpost IGPOST_CONFIG=/etc/igpost/config.json python3 -m igpost init >/dev/null
echo "installed. Next: igpost token set   (paste the token; nothing is shown)"
echo "then:        igpost find-account --save && igpost doctor"
