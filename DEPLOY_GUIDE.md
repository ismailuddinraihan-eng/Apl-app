# VPS-e deploy korar guide (Ubuntu 24.04, ~1 mash-er tournament)

Ei guide-e commands copy-paste korben. `203.0.113.5` er jaygay apnar server-er IP boshaben.

## 0. Ki ki lagbe
- Ekta VPS account (DigitalOcean / Vultr / Hetzner). Plan: 1 vCPU, 1 GB RAM, **Ubuntu 24.04**, region **Singapore** ba India.
- Domain optional. Domain na thakle free `203-0-113-5.sslip.io` type-er nam use korte paren (IP-er dot gulo `-` diye likhben). Eta niye certificate-e shomossha hole ekta shosta domain (prai $10-15/bochhor) nin.
- Apnar PC-te Windows PowerShell.

## 1. Server toiri
Provider-er website-e Ubuntu 24.04 server banan, password ba SSH key dien. Server-er **IP** ta likhe rakhun.

## 2. Server-e dhukun
PowerShell-e:
```
ssh root@203.0.113.5
```
(prothombar "yes" likhe Enter chapben, tarpor password.)

## 3. Dorkari software install
Server-e (ssh-er bhitor):
```
apt update && apt upgrade -y
apt install -y python3-venv python3-pip unzip ufw caddy
ufw allow OpenSSH
ufw allow 80
ufw allow 443
ufw --force enable
```

## 4. Project upload
Notun PowerShell window-e (apnar PC-te, zip file-er folder theke):
```
scp cricket_tournament_app.zip root@203.0.113.5:/opt/
```
Server-e:
```
cd /opt
unzip cricket_tournament_app.zip
ls /opt/cricket_app
```
`app.py`, `models.py`, `deploy` ityadi dekhte pawa uchit.

## 5. App user, Python environment
```
adduser --system --group --home /opt/cricket_app cricket
cd /opt/cricket_app
python3 -m venv venv
venv/bin/pip install -r requirements.txt
cp deploy/.env.example .env
python3 -c "import secrets; print(secrets.token_hex(32))"
```
Oi lomba code ta copy korun. Tarpor:
```
nano .env
```
- `ADMIN_PASSWORD=` er pashe **apnar nijer shokto password** likhun.
- `SECRET_KEY=` er pashe copy kora code paste korun.
- Baki line-gulo jemon ache temni thakbe.

Save: `Ctrl+O`, Enter, `Ctrl+X`. Tarpor:
```
chown -R cricket:cricket /opt/cricket_app
chmod 600 /opt/cricket_app/.env
```

## 6. App chalu
```
cp deploy/cricket.service /etc/systemd/system/cricket.service
systemctl daemon-reload
systemctl enable --now cricket
systemctl status cricket
```
`active (running)` dekhale thik. (Status theke berobar jonno `q` chapun.)

## 7. Website (HTTPS) chalu
Domain thakle age DNS-e ekta **A record** dien: nam = apnar domain, value = server IP.
```
sed -i 's/YOUR_DOMAIN/203-0-113-5.sslip.io/' deploy/Caddyfile
cp deploy/Caddyfile /etc/caddy/Caddyfile
systemctl reload caddy
```
(`203-0-113-5.sslip.io` er jaygay apnar domain ba nijer IP-er nam boshan.)

Browser-e `https://203-0-113-5.sslip.io` kholen. Home page dekhale shob thik. Prothombar certificate ante 10-30 second lagte pare.

## 8. Prothom byabohar
1. `https://apnar-domain/admin/login` e jan, `.env`-e deya password diye dhukun.
2. **Tournament** tab-e nam ar logo, **Teams** tab-e team ar logo, **Players** tab-e player ar photo dien.
3. **Matches** tab-e match schedule korun.


## 9. Backup (khub dorkari)
Tournament-er shob data `cricket.db` file ar `static/uploads` folder-e. Protibar ghonta-e backup nite:
```
crontab -e
```
(prothombar editor chaile `1` chapun) shesh-e ei line jog korun:
```
0 * * * * /opt/cricket_app/deploy/backup.sh
```
Backup jay `/opt/cricket_backups` e, 14 din rakhe. Nijer PC-te nite (PowerShell-e):
```
scp -r root@203.0.113.5:/opt/cricket_backups .
```
Match-er por protidin ekbar eta chalan.

## 10. Code bodlale (update)
Shudhu notun/bodlano file upload korun, `cricket.db`, `.env`, `static/uploads` kokhono overwrite korben na. Tarpor:
```
chown -R cricket:cricket /opt/cricket_app
systemctl restart cricket
```

## 11. Kajer shomoy kaje lage
| Dorkar | Command |
|---|---|
| App log dekha | `journalctl -u cricket -n 50 --no-pager` |
| App restart | `systemctl restart cricket` |
| Shesh error dekha | `journalctl -u cricket -p err -n 30 --no-pager` |
| Web server (Caddy) log | `journalctl -u caddy -n 50 --no-pager` |

**502 Bad Gateway:** `systemctl status cricket` dekhun, app cholche kina.
**HTTPS certificate ashche na:** domain/IP thikmoto server-e point kortese kina, ar port 80 ar 443 khola ache kina dekhun (`ufw status`).
**Scorer-e "Session expired":** page reload kore abar login korun.

## 12. Tournament shesh hole
1. Shesh backup nijer PC-te nin (step 9-er `scp` command).
2. Provider-er website-e server **delete/destroy** korun. Tahole ar bill ashbe na. Shudhu "power off" korle onek provider-e bill cholte thake.

## Kharach (anumanik)
- VPS: prai $5/mash (provider-er site-e ekhonkar dam dekhe nin).
- Domain: optional, prai $10-15/bochhor.
- Baki shob software free.
