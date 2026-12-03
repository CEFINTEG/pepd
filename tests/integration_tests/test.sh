#!/bin/sh
mkdir -p ./results
python tests.py --url http://localhost:18080 --scenario 1
python tests.py --url http://localhost:18080 --scenario 2
python tests.py --url http://localhost:18080 --scenario 3
python tests.py --url http://localhost:18080 --scenario 4
python tests.py --url http://localhost:18080 --scenario 5

python tests.py --url http://localhost:18080 --scenario 11
python tests.py --url http://localhost:18080 --scenario 12
python tests.py --url http://localhost:18080 --scenario 13
python tests.py --url http://localhost:18080 --scenario 14
python tests.py --url http://localhost:18080 --scenario 15
python tests.py --url http://localhost:18080 --scenario 16
python tests.py --url http://localhost:18080 --scenario 17
