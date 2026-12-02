# Run the Graphite desktop app without regenerating third-party licenses (~2 min).
#
# `tools/third-party-licenses/build.rs` deletes `tools/third-party-licenses/desktop.hash`
# whenever that crate is recompiled, and the desktop pipeline recompiles it on every run
# (`cef-dll-sys`'s features differ between the licenses tool's build and the app's), so the
# tool's cache is wiped before it gets a chance to check it. A guard process puts the hash
# back for as long as the pipeline runs.
#
# It is safe to restore a saved hash: the tool recomputes the hash from the current
# `Cargo.lock`, `frontend/package-lock.json`, CEF license text and the current output file,
# so if any of those actually changed the restore just mismatches and it regenerates.
function graphite-desktop --description 'Run the Graphite desktop app, keeping the license cache alive'
    set -l repo ~/Projects/Graphite
    set -l live $repo/tools/third-party-licenses/desktop.hash
    set -l cache ~/.cache/graphite-desktop-licenses.hash

    # First run: remember the generated hash so later rebuilds can restore it
    if not test -f $cache
        if test -f $live
            cp -f $live $cache
        end
    end

    cd $repo; or return 1

    if test -f $cache
        # Restore the hash whenever `build.rs` removes it, for at most 20 minutes
        fish -c "for i in (seq 12000); test -f '$live'; or cp -f '$cache' '$live' 2>/dev/null; sleep 0.1; end" &
        set -l guard $last_pid
    end

    command cargo run desktop $argv
    set -l code $status

    set -q guard; and kill $guard 2>/dev/null
    test -f $live; and cp -f $live $cache
    return $code
end
