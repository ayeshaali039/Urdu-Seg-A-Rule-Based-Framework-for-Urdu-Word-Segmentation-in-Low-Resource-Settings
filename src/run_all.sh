#!/usr/bin/env bash
# Rebuild everything from the raw inputs. Usage: bash src/run_all.sh <ATTACHMENT_DIR> <split: dev|test>
set -euo pipefail
A="$1"; SPLIT="${2:-test}"
cd "$(dirname "$0")/.."
python3 src/build_gold_v2.py "$A/anotator_1_500.csv" "$A/anotator_2_500.csv" "$A/preprocessed_5000.csv" "$A/noisy_raw_5000.csv" data/v2 --adjudicated data/v2/adjudicated.csv > /dev/null
python3 src/make_noisy_gold.py data/v2/gold_v2.csv data/v2/gold_v2_noisy.csv
python3 src/make_adjudication_xlsx.py data/v2 data/v2/adjudication.xlsx
python3 src/predict.py build-lexicon "$A/preprocessed_5000.csv" src/resources/lexicon.tsv
mkdir -p results/clean results/noisy
python3 src/predict.py run "$A/preprocessed_5000.csv" results/clean --name urduseg --whitespace
python3 src/predict.py run "$A/noisy_raw_5000.csv"    results/noisy --name urduseg --whitespace
for r in repair_broken split_fused split_omission mwe separate normalize; do
  python3 src/predict.py run "$A/preprocessed_5000.csv" results/clean --name no_$r --disable $r
  python3 src/predict.py run "$A/noisy_raw_5000.csv"    results/noisy --name no_$r --disable $r
done
for V in clean noisy; do
  G=data/v2/gold_v2.csv; [ "$V" = noisy ] && G=data/v2/gold_v2_noisy.csv
  P="--pred Urdu-Seg=results/$V/pred_urduseg.csv --pred Whitespace=results/$V/pred_whitespace.csv"
  for r in repair_broken split_fused split_omission mwe separate normalize; do P="$P --pred no_$r=results/$V/pred_no_$r.csv"; done
  # baseline predictions produced by the notebook, if present
  for f in results/$V/baseline_*.csv; do [ -e "$f" ] || continue; n=$(basename "$f" .csv); P="$P --pred ${n#baseline_}=$f"; done
  echo "== $V input, $SPLIT split"
  python3 src/evaluate.py --gold $G --split $SPLIT $P --ref Whitespace --out results/metrics_${V}_${SPLIT}.json
done
