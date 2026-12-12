NR == 1 {
    num_cols = NF
    for (col = 1; col <= num_cols; col++) {
        col_min[col] = $col
    }
}

{
    row_max[NR] = row_maximum(num_cols)

    for (col = 1; col <= num_cols; col++) {
        if ($col < col_min[col]) {
            col_min[col] = $col
        }
    }
}

END {
    # Invariant: col_min[c] <= cell[r, c] <= row_max[r] for every cell,
    # so row_max[r] == col_min[c] holds iff (r, c) is a saddle point.
    for (row = 1; row <= NR; row++) {
        for (col = 1; col <= num_cols; col++) {
            if (row_max[row] == col_min[col]) {
                print row, col
            }
        }
    }
}

function row_maximum(cols,    col, max_val) {
    max_val = $1
    for (col = 2; col <= cols; col++) {
        if ($col > max_val) {
            max_val = $col
        }
    }
    return max_val
}
