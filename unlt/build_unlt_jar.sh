#!/bin/bash
# Builds unlt_batch.jar: UNLT's word tokenizer (unchanged source from github.com/UCREL/UNLT),
# the UNLTBatch driver, and UNLT's released resources (Resources/UNLT-WT) at the classpath
# locations UNLT reads them from.
set -e
U=${1:-/home/claude/unlt_dl/unlt}          # UNLT repository
S=${2:-/home/claude/unlt_stage}            # staging folder
HERE=$(cd "$(dirname "$0")" && pwd)
rm -rf "$S"; mkdir -p "$S/classes" "$S/res/resources" "$S/res/Output"
cd "$U/UNLT"
javac --release 8 -nowarn -encoding UTF-8 -cp "lib/*" -sourcepath src -d "$S/classes" \
      src/com/unlptk/tokenizer/UrduWordTokenizer.java "$HERE/UNLTBatch.java" 2>&1 | grep -v "Picked up" || true
R="$U/Resources/UNLT-WT"
# UNLT's loader (Dictionary.loadMorphemsDictionary) cannot read entries shorter than two characters;
# the released dictionary has 9 single-letter entries, which are left out (all other entries unchanged).
python3 -c "import sys; L=open(sys.argv[1],encoding='utf-8').read().split('\n'); K=[l for l in L if len(l.lstrip('\ufeff'))>=2]; open(sys.argv[2],'w',encoding='utf-8').write('\n'.join(K)+'\n'); print('morphemes kept',len(K),'dropped',len([l for l in L if l.strip() and len(l.lstrip(chr(65279)))<2]))" "$R/UNLT-Morphemes-Dictionary.txt" "$S/res/resources/morphem_list.txt"
cp "$U/UNLT/resources/key_words_list.txt"       "$S/res/resources/key_words_list.txt"
cp "$R/UNLT-Multiwords_Dictionary.txt"          "$S/res/.\\resources\\multiwords_dictionary.txt"
cp "$U/UNLT/resources/stopwords.txt"            "$S/res/.\\resources\\stopwords.txt"
cp "$R/UNLT-WT-1Grams-Trainining-Dataset.txt"   "$S/res/Output/tokens.txt"
cp "$R/UNLT-WT-2Grams-Trainining-Dataset.txt"   "$S/res/Output/tokens_bigram.txt"
cp "$R/UNLT-WT-3Grams-Trainining-Dataset.txt"   "$S/res/Output/tokens_trigram.txt"
cp "$U/README.md" "$S/res/UNLT_README.md"
printf 'Main-Class: UNLTBatch\n' > "$S/manifest.txt"
cd "$S"
jar cfm unlt_batch.jar manifest.txt -C classes . -C res .
ls -la "$S/unlt_batch.jar"
