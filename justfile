alias u := update
alias s := sync
alias ds := deinit-submodule

update msg:
    git add .
    git commit -m "{{ msg }}"
    git push

# Fast-forward submodules to remote tips without local merge commits.
sync:
    python scripts/sync_submodules.py

bootstrap:
    git submodule update --init --recursive
    ./scripts/bootstrap.sh

deinit-submodule path:
    git submodule deinit -f -- {{ path }}
    rm -rf .git/modules/{{ path }}
    git rm -f {{ path }}

ostep:
    cursor os/ostep-code

cs61c:
    cursor csa/cs61c

minirv32:
    cursor csa/minirv32
