## DowagerMod autoplay test driver.
##
## Dormant unless %LOCALAPPDATA%\DowagerMod\Autoplay\autoplay.cfg exists (the
## runner tools\test_autoplay.ps1 creates and removes it). When active it:
##   - optionally hands every player to the AI (setAIAutoPlay) after a save loads;
##   - writes a per-turn progress line and status file the runner polls;
##   - runs cheap game-state sanity checks each turn;
##   - writes done.txt once the configured stop turn is reached.
## It never raises into the game: every failure is recorded in errors.txt.
## Must stay Python 2.4 compatible (no with/ternary/json).

from CvPythonExtensions import *
import os
import time

gc = CyGlobalContext()

_state = {'checked': False, 'enabled': False, 'config': {}, 'started': 0.0, 'done': False}


def _dir():
	return os.path.join(os.environ.get('LOCALAPPDATA', ''), 'DowagerMod', 'Autoplay')


def _path(name):
	return os.path.join(_dir(), name)


def _append(name, text):
	try:
		f = open(_path(name), 'a')
		try:
			f.write(text + '\n')
		finally:
			f.close()
	except Exception:
		pass


def _write(name, text):
	try:
		tmp = _path(name + '.tmp')
		f = open(tmp, 'w')
		try:
			f.write(text)
		finally:
			f.close()
		if os.path.exists(_path(name)):
			os.remove(_path(name))
		os.rename(tmp, _path(name))
	except Exception, e:
		_append('errors.txt', 'write %s failed: %s' % (name, e))


def _config():
	if not _state['checked']:
		_state['checked'] = True
		cfg = _path('autoplay.cfg')
		if os.path.isfile(cfg):
			_state['enabled'] = True
			_state['started'] = time.time()
			values = {}
			f = open(cfg, 'r')
			try:
				for line in f.readlines():
					line = line.strip()
					if line and not line.startswith('#') and '=' in line:
						key, value = line.split('=', 1)
						values[key.strip()] = value.strip()
			finally:
				f.close()
			_state['config'] = values
	return _state['config']


def isActive():
	try:
		_config()
	except Exception:
		return False
	return _state['enabled']


def _int(key, default):
	try:
		return int(_config().get(key, default))
	except Exception:
		return default


def _sanityFailures():
	failures = []
	game = gc.getGame()
	for iPlayer in range(gc.getMAX_PLAYERS()):
		player = gc.getPlayer(iPlayer)
		if not player.isAlive():
			continue
		if player.getGold() < 0:
			failures.append('player %d negative gold %d' % (iPlayer, player.getGold()))
		counted = 0
		(city, it) = player.firstCity(False)
		while city:
			counted += 1
			plot = city.plot()
			if plot is None or plot.isNone():
				failures.append('player %d city %d has no plot' % (iPlayer, city.getID()))
			elif plot.getOwner() != iPlayer:
				failures.append('player %d city %d plot owned by %d' % (iPlayer, city.getID(), plot.getOwner()))
			(city, it) = player.nextCity(it, False)
		if counted != player.getNumCities():
			failures.append('player %d city count %d != getNumCities %d' % (iPlayer, counted, player.getNumCities()))
		(unit, it) = player.firstUnit(False)
		while unit:
			plot = unit.plot()
			if plot is None or plot.isNone():
				failures.append('player %d unit %d has no plot' % (iPlayer, unit.getID()))
			(unit, it) = player.nextUnit(it, False)
	if game.getGameTurn() < 0:
		failures.append('negative game turn')
	return failures


def _selfPillageTypes():
	if 'self_pillage' not in _state:
		types = {}
		for i in range(gc.getNumImprovementInfos()):
			# Intact and pillaged forms both reach a pillage self-loop.
			pillage = gc.getImprovementInfo(i).getImprovementPillage()
			if pillage >= 0 and gc.getImprovementInfo(pillage).getImprovementPillage() == pillage:
				types[i] = 1
		_state['self_pillage'] = types
	return _state['self_pillage']


def _selfPillageTiles():
	# Tiles whose improvement's pillage chain ends in a self-loop (Royal Canal /
	# Caravan Station, intact or pillaged). The AI froze evaluating these
	# before the CvCityAI loop guard.
	types = _selfPillageTypes()
	if not types:
		return 0
	cmap = gc.getMap()
	count = 0
	for i in range(cmap.numPlots()):
		if cmap.plotByIndex(i).getImprovementType() in types:
			count += 1
	return count


def _summary(turn):
	alive = 0
	cities = 0
	units = 0
	for iPlayer in range(gc.getMAX_PLAYERS()):
		player = gc.getPlayer(iPlayer)
		if player.isAlive():
			alive += 1
			cities += player.getNumCities()
			units += player.getNumUnits()
	return 'turn=%d alive=%d cities=%d units=%d pillage_loop_tiles=%d' % (
		turn, alive, cities, units, _selfPillageTiles())


def onSessionStart(kind):
	if not isActive():
		return
	try:
		game = gc.getGame()
		_append('progress.txt', 'session=%s turn=%d label=%s' % (kind, game.getGameTurn(), _config().get('label', '')))
		civs = []
		for iPlayer in range(gc.getMAX_CIV_PLAYERS()):
			player = gc.getPlayer(iPlayer)
			if player.isAlive():
				civs.append(gc.getCivilizationInfo(player.getCivilizationType()).getType())
		_append('progress.txt', 'civs=%s' % ','.join(civs))
		turns = _int('ai_autoplay_turns', 0)
		if turns > 0 and game.getAIAutoPlay() == 0:
			game.setAIAutoPlay(turns)
			_append('progress.txt', 'setAIAutoPlay=%d' % turns)
		_write('status.txt', 'state=running\n' + _summary(game.getGameTurn()) + '\n')
	except Exception, e:
		_append('errors.txt', 'onSessionStart: %s' % e)


def _injectImprovement(iGameTurn):
	# Scenario hook for regression tests: place a configured improvement on a
	# land tile next to each player's first city so the AI must evaluate it.
	name = _config().get('inject_improvement', '')
	if not name or _state.get('injected') or iGameTurn < _int('inject_turn', 1):
		return
	_state['injected'] = True
	eImprovement = gc.getInfoTypeForString(name)
	if eImprovement < 0:
		_append('errors.txt', 'inject: unknown improvement %s' % name)
		return
	placed = 0
	for iPlayer in range(gc.getMAX_CIV_PLAYERS()):
		player = gc.getPlayer(iPlayer)
		if not player.isAlive():
			continue
		(city, it) = player.firstCity(False)
		if not city:
			continue
		for iIndex in range(1, 9):
			plot = city.getCityIndexPlot(iIndex)
			if plot is None or plot.isNone() or plot.isCity() or plot.isWater() or plot.isPeak():
				continue
			if plot.getOwner() != iPlayer or plot.getImprovementType() != -1:
				continue
			plot.setImprovementType(eImprovement)
			placed += 1
			_append('progress.txt', 'inject=%s player=%d plot=%d,%d' % (name, iPlayer, plot.getX(), plot.getY()))
			break
	_append('progress.txt', 'inject_total=%d' % placed)


def onBeginGameTurn(iGameTurn):
	if not isActive() or _state['done']:
		return
	try:
		_injectImprovement(iGameTurn)
		failures = _sanityFailures()
		line = _summary(iGameTurn) + ' sanity_failures=%d' % len(failures)
		_append('progress.txt', line)
		for failure in failures:
			_append('sanity.txt', 'turn=%d %s' % (iGameTurn, failure))
		stop = _int('stop_turn', 0)
		if stop > 0 and iGameTurn >= stop:
			_state['done'] = True
			_write('done.txt', 'state=done\n' + line + '\n')
		else:
			_write('status.txt', 'state=running\n' + line + '\n')
	except Exception, e:
		_append('errors.txt', 'onBeginGameTurn %d: %s' % (iGameTurn, e))
