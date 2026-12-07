# Default FS = " " trims leading/trailing spaces and collapses whitespace runs
{
    printf "NF=%d x=[%s] y=[%s] sum=%g\n", NF, $1, $2, $1 + $2
}
