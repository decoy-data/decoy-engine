//! `derive_position_index_array`: the positional-PRF index kernel (NATIVE-THREADS-DEFAULT S2b).

use arrow_array::{Array, UInt64Array};
use arrow_buffer::{BooleanBuffer, NullBuffer, ScalarBuffer};

use crate::positional::PositionalPrfContext;

use super::ranges::{
    assembly_error, first_error_by_row_index, partition_index_tasks, run_range_tasks,
};
use super::{BatchError, PoolSize};

/// One `uint64` index per row of `positions`, null in -> null out, byte-identical at every thread
/// count (each index depends only on its own row number). Check order matches the Python
/// reference: `pool_size` first, then the root, then the namespace; unlike `derive_index`, an
/// empty batch still validates all three, because the key schedule is built once per call.
pub fn derive_position_index_array(
    positions: &UInt64Array,
    root: &[u8],
    namespace: &str,
    code: u64,
    pool_size: i64,
    threads: usize,
) -> Result<UInt64Array, BatchError> {
    derive_position_index_array_typed(
        positions,
        root,
        namespace,
        code,
        PoolSize::Int(pool_size),
        threads,
    )
}

pub fn derive_position_index_array_typed(
    positions: &UInt64Array,
    root: &[u8],
    namespace: &str,
    code: u64,
    pool_size: PoolSize,
    threads: usize,
) -> Result<UInt64Array, BatchError> {
    let pool_size = match pool_size {
        PoolSize::NotAnInteger => return Err(BatchError::PoolSizeType),
        PoolSize::Int(n) if n < 1 => return Err(BatchError::PoolSizeInvalid),
        PoolSize::Int(n) if n > (1i64 << 56) => return Err(BatchError::PoolSizeOverflow),
        PoolSize::Int(n) => n as u64,
    };
    let ctx = PositionalPrfContext::new(root, namespace)?;

    let len = positions.len();
    // A fresh bitmap, never `positions.nulls().cloned()`, which would pin the imported FFI array.
    let nulls = positions
        .nulls()
        .map(|nb| NullBuffer::new(BooleanBuffer::from_iter(nb.iter())));
    let non_null = len - positions.null_count();
    let mut values = vec![0u64; len];
    if non_null > 0 {
        let source = positions.values();
        let tasks = partition_index_tasks(positions, &mut values, threads, non_null);
        let results = run_range_tasks(tasks, |task| {
            ctx.fill_indices(code, &source[task.row_lo..task.row_hi], pool_size, task.out);
            Ok::<(), (usize, BatchError)>(())
        })?;
        if let Some(err) = first_error_by_row_index(results) {
            return Err(err);
        }
    }
    UInt64Array::try_new(ScalarBuffer::from(values), nulls).map_err(assembly_error)
}
