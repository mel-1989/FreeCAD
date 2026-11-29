// SPDX-License-Identifier: LGPL-2.1-or-later

// One flag shared by the code that must lock only while a parallel recompute level runs
// (StringHasher, IndexedName). It changes only on the calling thread of Document::recompute,
// while no worker is running, so a locked scope never straddles a change.

#ifndef APP_PARALLELFLAG_H
#define APP_PARALLELFLAG_H

#include <FCGlobal.h>

#include <atomic>

namespace App::ParallelRecompute
{
AppExport extern std::atomic<bool> g_levelRunning;
}

#endif
