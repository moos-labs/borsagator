# shift_plus_asymmetric_91plus

## STALE after 1005i i-2 (r21 denominator)


The files in this directory were produced with the earlier r21 denominator (21 x the mean daily count over the preceding 250 sessions). The registration (docs/round175_qrf_design_prereg.md, line 20) defines it as the ticker's mean 21-session count over the preceding 250 sessions, and the code now computes that (`qrf_centre.mean_21_session_count`, also used by `score_qrf_centre_91plus.dense_features`). The two differ whenever daily counts are not uniform. These artefacts are NOT regenerated in this change and are marked stale: do not read their numbers as results of the current code. Regeneration needs the harvest and capture inputs and a dated amendment decision, and is not part of this commit.
