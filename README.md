# AutoDJ Video Studio (core build)
Install (Ubuntu): `bash install.sh`. Run: `.venv/bin/python app.py`. Test: `bash test.sh`.
Command line: `.venv/bin/python engine.py FOLDER -o mix.mp4 --height 720 --dj "Name" --drop my_tag.wav`
No compile step. To resume a cancelled render, use the same output name. Delete the hidden `_work` folder afterwards to free space.

Works: folder scan, duplicate skip, BPM analysis, tempo ordering, beatmatching (up to 8% stretch), bass swap,
music video transitions, waveform visuals for audio-only files, title and DJ name overlay, DJ Uncle Cee voice tag, loop roll, scratch, echo-out, riser, air horn, siren, impact,
12 video transitions, H.264/AAC export.

Not built yet: key detection, phrase/intro/outro detection, reverb, flanger, 4 sampler slots, manual decks,
video editor, hardware encoding, playlists, logo/intro/outro, Mixxx integration.

Limits: assumes a steady tempo (live drummers may drift); beats are aligned but bar 1 is not detected.
