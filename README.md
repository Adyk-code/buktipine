# BuktiPine — agen riset yang menolak mengarang angka

Personal agent untuk Fly Hack-mas (26 Des 2026 – 1 Jan 2027) yang berjalan di
sebuah Fly Sprite dan membaca dokumen riset dari Pinecone lewat Sprites
connector. API key Pinecone dipegang organisasi Fly dan tidak pernah masuk
Sprite maupun kode ini.

## Masalahnya
Agen riset biasa menjawab percaya diri walau buktinya kosong, bertentangan,
atau angkanya hasil karangan (mis. total pool hadiah dikutip sebagai hadiah
juara pertama). BuktiPine membalik default-nya: **abstain itu jawaban sah**.

## Aturan guard
1. Jawaban hanya dari dokumen yang terambil, tiap klaim bersitasi `[doc-id]`.
2. Angka apa pun di jawaban yang tidak ada di bukti → seluruh jawaban
   diblokir (`BLOCKED_NUMBER`), tidak ada kebocoran parsial.
3. Bukti kosong / tidak menjawab → `ABSTAIN_EMPTY`.
4. Dua dokumen menyebut fakta sama dengan angka berbeda → `ABSTAIN_CONFLICT`,
   kedua sitasi ditampilkan, agen tidak memilih pemenang.
5. Peringkat yang ditanyakan tidak ada di bukti (juara ketiga padahal bukti
   hanya pertama/kedua) → abstain, bukan mengutip peringkat tetangga.

## Arsitektur
```
pertanyaan → Pinecone (Sprites connector gateway, tanpa key di Sprite)
           → dokumen + skor → guard sitasi/angka/konflik → jawaban | abstain
```
- `buktipine.py` — agent + guard + klien connector Pinecone (stdlib saja).
  Jalur connector: target index by name
  (`/indexes/{name}/documents/upsert`, `/indexes/{name}/documents/search`),
  header `X-Pinecone-Api-Version: 2026-10`. Bentuk payload wajib diverifikasi
  ulang live di dalam Sprite sebelum demo.
- `data/dokumen-sintetis.json` — corpus sintetis lokal untuk demo/eval.
- `test_buktipine.py` — 11 unit test.
- `run_eval.py` + `eval_cases.json` — eval sintetis 10 kasus.

## Jalankan lokal (tanpa akun, tanpa key)
```bash
python3 buktipine.py "Berapa hadiah juara pertama?"
python3 buktipine.py "Berapa harga tiket masuk acara sintetis?"   # abstain konflik
python3 -m unittest
python3 run_eval.py
```

## Jalankan di Sprite
Lihat `SPRITE-RUNBOOK.md`. Intinya: `fly auth login` (Ady approve di browser),
`fly sprites create -o ririn-alnatia buktibox --skip-console`, salin folder ini
ke Sprite, ambil `gateway_base_url` Pinecone dari
`fly sprites connectors list --json`, set `PINECONE_CONNECTOR_BASE_URL`, jalan.

## Demo live
Sprite `buktibox`: https://buktibox-camam.sprites.app
Verdict live 26 Des 2026: juara pertama dijawab 2500 dolar bersitasi
[doc-hadiah] (total pool 5000 tidak dikutip sebagai juara pertama), harga
tiket konflik → ABSTAIN_CONFLICT dua sitasi, presiden Mars dan juara ketiga
→ ABSTAIN_EMPTY.

## Batas jujur
- Eval 10/10 di dataset kecil buatan sendiri yang aturannya dituning terhadap
  dataset itu — bukan bukti generalisasi.
- Kata bilangan ("dua ratus lima puluh dolar") belum dikenali guard angka.
- Jawaban ekstraktif (mengutip kalimat sumber), bukan parafrase LLM; itu
  disengaja supaya setiap kata bisa ditelusur ke sitasi.
- Jalur Pinecone connector teruji live 26 Des 2026 di Sprite `buktibox`:
  index dokumen `buktipine` (schema FTS `body`, managed aws us-east-1),
  upsert 6 dokumen sintetis, search BM25 lewat gateway
  `http://sprite.internal/v1/gateway/pinecone/<connection_id>` tanpa API
  key di Sprite. Verdict live: ANSWER bersitasi [doc-hadiah] 2500 dolar,
  ABSTAIN_CONFLICT [doc-konflik-a]/[doc-konflik-b], ABSTAIN_EMPTY presiden
  Mars, ABSTAIN_EMPTY juara ketiga. Unit test 11/11 + eval 10/10 juga lolos
  di dalam Sprite. Spend limit Sprite dipasang $1.
