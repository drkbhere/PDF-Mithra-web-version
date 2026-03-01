#!/usr/bin/env bash
# deploy.sh — one-command deploy for Pdf-Mithra on a Hostinger Ubuntu VPS
# Run from the repo root:  bash web/deploy.sh
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"   # now we are inside web/

echo "==> 0. Ensuring python3-venv is installed…"
apt-get install -y -q python3-venv python3-pip

echo "==> 1. Creating Python virtual environment…"
python3 -m venv venv
venv/bin/pip install --quiet --upgrade pip
venv/bin/pip install --quiet -r backend/requirements.txt
echo "    Dependencies installed."

echo "==> 2. Installing systemd unit…"
sudo cp pdfmithra.service /etc/systemd/system/pdfmithra.service

echo "==> 3. Installing nginx site config…"
sudo cp nginx.conf /etc/nginx/sites-available/pdfmithra
sudo ln -sf /etc/nginx/sites-available/pdfmithra /etc/nginx/sites-enabled/pdfmithra

echo "==> 4. Reloading systemd and (re)starting Pdf-Mithra…"
sudo systemctl daemon-reload
sudo systemctl enable pdfmithra
sudo systemctl restart pdfmithra

echo "==> 5. Testing and reloading nginx…"
sudo nginx -t
sudo systemctl reload nginx

echo ""
echo "Done!"
echo "  Service status : sudo systemctl status pdfmithra"
echo "  Logs           : sudo journalctl -u pdfmithra -f"
echo "  Verify locally : curl -s http://localhost | head -5"
echo ""
echo "To enable HTTPS (after pointing DNS to this server):"
echo "  sudo certbot --nginx -d your-domain.com"
