# buddy-llc output for the 19 R1 ops (official v0.1.9 release, 100cd561)

Command (the xame feature is what makes it work; last week's `+buddyext` flags abort):

    buddy-llc -filetype=asm -mtriple=riscv64 -target-abi=lp64 \
        -mattr=+m,+xame,+xame-gem5 -verify-machineinstrs r1_native_<insn>.ll -o <insn>.s

19/19 OK. Each file is one tiny function whose body is the single Ztt instruction.
The `.attribute 5, "...xame0p6"` line is the compiler recording the target extension.
