# antyholod-video

Щоденний генератор Reels для «Антихолод».

- `content.json` — хуки, підписи, бейджі, контакти.
- `gen/make_reels.py` — збирає ролики з фото/відео.
- `.github/workflows/daily.yml` — щодня о 05:00 (Київ) робить 10 роликів і кладе їх з `queue.json` у гілку `media`, звідки їх публікує Make.
