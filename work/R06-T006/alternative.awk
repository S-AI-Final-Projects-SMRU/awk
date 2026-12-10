# These variables are initialized on the command line (using '-v'):
# -direction
@load "ordchr"

BEGIN {
    ORD_SUM = ord("a") + ord("z")
}

{
    line = tolower($0)
    gsub(/[^a-z0-9]/, "", line)
    n = length(line)
    for (i = 1; i <= n; i++) {
        if (direction != "decode" && i > 1 && (i - 1) % 5 == 0) {
            printf " "
        }
        ch = substr(line, i, 1)
        printf "%s", (ch ~ /[a-z]/ ? chr(ORD_SUM - ord(ch)) : ch)
    }
    printf "\n"
}
