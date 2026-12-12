# Setting FS to a regex like "[ ]" disables AWK's special whitespace mode
BEGIN { FS = "[ ]" }
{
    printf "NF=%d x=[%s] y=[%s] sum=%g\n", NF, $1, $2, $1 + $2
}
