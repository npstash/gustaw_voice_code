# Audio samples of the tests on the target machine

The tests in [test_target.py](../../test_target.py) use these samples (QAS-001, QAS-014). All files are 16 kHz, mono, 16-bit WAV.

| File | Content | Source and licence |
| --- | --- | --- |
| `car_noise_prius.wav` | 6 s of noise in a moving car (Toyota Prius, a louder car than the car of the owner), no speech | A recording that the owner gave, 1:03 to 1:09 |
| `fleurs_en_1.wav` … `fleurs_en_6.wav` | Read English speech, 5 to 12 s each | [FLEURS](https://huggingface.co/datasets/google/fleurs), dev set `en_us`. Google, CC BY 4.0 |
| `fleurs_pl_1.wav` … `fleurs_pl_6.wav` | Read Polish speech, 5 to 12 s each | [FLEURS](https://huggingface.co/datasets/google/fleurs), dev set `pl_pl`. Google, CC BY 4.0 |
| `fleurs.json` | The transcript, the length and the FLEURS file of each speech sample | As above |

FLEURS: Conneau et al., "FLEURS: Few-shot Learning Evaluation of Universal Representations of Speech", 2022. The samples are converted from 32-bit float to 16-bit. The content is not changed.
