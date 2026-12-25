# OpenBench builds with `make EXE=<name>` (and may pass CXX); keep both working.
EXE      ?= chesssi
CXX      ?= g++
ARCH     ?= native
LDFLAGS  ?= -pthread

# Apple Silicon and other ARM machines take -mcpu; x86 takes -march.
ifneq ($(filter arm64 aarch64,$(shell uname -m 2>/dev/null)),)
    ARCHFLAG := -mcpu=$(ARCH)
else
    ARCHFLAG := -march=$(ARCH)
endif

CXXFLAGS ?= -std=c++20 -O3 $(ARCHFLAG) -DNDEBUG -Wall -Wextra

# `make TUNE=1`: the search constants become UCI options for scripts/spsa.py.
ifdef TUNE
    CXXFLAGS += -DTUNE
endif

# The network compiled in as the default evaluation (OpenBench passes EVALFILE too). Empty: PeSTO.
# nets/README.md records where each network came from. Written by `chesssi savenet`, all running processes share it; a
# file straight from the trainer works too, with a copy in every process.
EVALFILE ?= nets/net50-csnr-k12-h1024-t256.nnue
ifneq ($(EVALFILE),)
    NETFLAGS := -DEVALFILE='"$(abspath $(EVALFILE))"'
endif

ifeq ($(OS),Windows_NT)
    LDFLAGS += -static
endif

SRCS := $(wildcard src/*.cpp)
HDRS := $(wildcard src/*.h)

.PHONY: all pgo debug test test-rfp bench clean

all: $(EXE)

$(EXE): $(SRCS) $(HDRS) $(EVALFILE)
	$(CXX) $(CXXFLAGS) $(NETFLAGS) $(SRCS) -o $(EXE) $(LDFLAGS)

# The same engine, faster: built twice, the second time with a profile of its own bench and with link-time
# optimisation. Best with clang (its llvm-profdata must be beside it): make pgo CXX=clang++
ifneq ($(findstring clang,$(shell $(CXX) --version 2>/dev/null)),)
    PGO_LTO   := -flto -fuse-ld=lld
    PGO_BUILD := -fprofile-instr-generate
    PGO_USE   := -fprofile-instr-use=pgo.profdata
    PGO_MERGE := $(or $(wildcard $(dir $(shell command -v $(CXX)))llvm-profdata),llvm-profdata) merge -o pgo.profdata default.profraw
else
    PGO_BUILD := -fprofile-generate
    PGO_USE   := -fprofile-use -fprofile-correction -Wno-missing-profile
    PGO_MERGE := true
endif
pgo: $(SRCS) $(HDRS) $(EVALFILE)
	$(CXX) $(CXXFLAGS) $(NETFLAGS) $(PGO_LTO) $(PGO_BUILD) $(SRCS) -o $(EXE) $(LDFLAGS)
	./$(EXE) bench 14 > /dev/null
	$(PGO_MERGE)
	$(CXX) $(CXXFLAGS) $(NETFLAGS) $(PGO_LTO) $(PGO_USE) $(SRCS) -o $(EXE) $(LDFLAGS)
	rm -f *.gcda default.profraw pgo.profdata

# Unoptimised build with sanitizers for hunting crashes and undefined behaviour.
debug:
	$(CXX) -std=c++20 -O1 -g -fsanitize=address,undefined -Wall -Wextra $(SRCS) -o $(EXE)-debug $(LDFLAGS)

# Move generator correctness: every count in tests/perft.epd up to depth 5.
test: $(EXE) $(EXE)-rfp-tests $(EXE)-nnue-generation-tests
	./$(EXE) perftsuite tests/perft.epd 5
	./$(EXE)-rfp-tests
	./$(EXE)-nnue-generation-tests
	bash tests/bench.sh ./$(EXE)
ifneq ($(EVALFILE),)
	bash tests/evalfile.sh ./$(EXE) $(abspath $(EVALFILE))
	bash tests/draw.sh ./$(EXE)
	bash tests/dead_draw.sh ./$(EXE)
endif

# Search boundaries for the shallow reverse futility trial.
$(EXE)-rfp-tests: tests/rfp.cpp $(SRCS) $(HDRS)
	$(CXX) $(CXXFLAGS) tests/rfp.cpp $(filter-out src/main.cpp src/uci.cpp src/search.cpp src/datagen.cpp,$(SRCS)) -o $@ $(LDFLAGS)

$(EXE)-nnue-generation-tests: tests/nnue_generation.cpp src/position.cpp src/movegen.cpp src/bitboard.cpp src/tt.cpp $(HDRS)
	$(CXX) $(CXXFLAGS) $(filter %.cpp,$^) -o $@ $(LDFLAGS)

test-rfp: $(EXE)-rfp-tests
	./$(EXE)-rfp-tests

bench: $(EXE)
	./$(EXE) bench

clean:
	rm -f $(EXE) $(EXE).exe $(EXE)-debug $(EXE)-rfp-tests $(EXE)-nnue-generation-tests
