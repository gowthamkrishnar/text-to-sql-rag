#!/bin/bash
# Generate the synthetic patients used by the `synthea` schema (about 1,000), biased toward diabetes and hypertension.
#   bash scripts/generate_synthea.sh
# Needs Java 11+ and the Synthea jar. JAVA=... and SYNTHEA_JAR=... override the default locations.
#   jar: https://github.com/synthetichealth/synthea/releases/download/master-branch-latest/synthea-with-dependencies.jar
# Two runs with fixed seeds and one thread (so the output is repeatable), merged later by scripts/load_synthea.py:
#   cardio : adults 35-85 kept only if they have type 2 diabetes or essential hypertension (config/synthea/*.json)
#   general: people of every age, no filter
set -e
cd "$(dirname "$0")/.."
OUT="$PWD/datasets/clinical/synthea"
JAVA="${JAVA:-$PWD/datasets/clinical/tools/jre/Contents/Home/bin/java}"
[ -x "$JAVA" ] || JAVA=java
JAR="${SYNTHEA_JAR:-$PWD/datasets/clinical/tools/synthea.jar}"
mkdir -p "$OUT/home"
COMMON=(-cs 2026 -r 20261201 -e 20261201 --generate.thread_pool_size 1 --exporter.csv.export true
        --exporter.fhir.export false --exporter.hospital.fhir.export false --exporter.practitioner.fhir.export false
        --exporter.years_of_history 3)
"$JAVA" -Xmx3g -Duser.home="$OUT/home" -jar "$JAR" -p "${CARDIO_N:-550}" -s 101 -a 35-85 \
  -k config/synthea/keep_cardiometabolic.json "${COMMON[@]}" --exporter.baseDirectory "$OUT/cardio/" Massachusetts > "$OUT/cardio.log" 2>&1 &
"$JAVA" -Xmx3g -Duser.home="$OUT/home" -jar "$JAR" -p "${GENERAL_N:-300}" -s 202 \
  "${COMMON[@]}" --exporter.baseDirectory "$OUT/general/" Massachusetts > "$OUT/general.log" 2>&1 &
wait
tail -n 8 "$OUT/cardio.log" "$OUT/general.log"
wc -l "$OUT"/*/csv/patients.csv
