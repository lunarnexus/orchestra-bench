#!/bin/bash
set -eu
printf 'orchestra-' > /app/part-a.txt
printf 'harbor-ok\n' > /app/part-b.txt
cat /app/part-a.txt /app/part-b.txt > /app/result.txt
