"""Labelled free-text disruption reports for measuring the extractor.

Each row is (text, expected disruption type or None, expected delay minutes or None).

Why four lists: a test set stops measuring anything the moment a rule is adjusted
after reading its misses. So every set is used up once and then retired.

TUNED          the phrases the rules were first built from. A regression guard only.
SPENT          two held-out sets that were measured, then used to fix rules, so they
               are no longer independent. Measured BEFORE those fixes:
                 set 1 (30 phrases): 26/30 type (87%)
                 set 2 (20 phrases): 12/20 type (60%), 3 of the misses confidently wrong
               and after: set 1 30/30, set 2 15/20 with none confidently wrong. The
               drop from 87% to 60% on a fresh set is the real lesson: a reused set
               flatters.
HELDOUT        20 phrases written after all of the above, measured exactly once, with
               no rule changed afterwards: 17/20 type (85%), 20/20 duration, one
               confident error (a weather QUESTION read as a disruption, below). This is
               the current honest estimate. The next time a rule changes for one of
               its misses, move it to SPENT and write a new one.
"""

# the original 30
TUNED = [
    ('My Mumbai to Delhi flight is delayed by 95 minutes', 'flight-delay', 95),
    ('Flight delayed 3 hours', 'flight-delay', 180),
    ('IndiGo 6E 2173 BOM-DEL is delayed. New departure 09:35 (was 08:00)', 'flight-delay', 95),
    ('our flight got pushed by 2 hrs', 'flight-delay', 120),
    ('flight is running 45 mins late', 'flight-delay', 45),
    ('The Delhi to Leh flight has been cancelled', 'flight-cancellation', None),
    ('airline cancelled my flight this morning', 'flight-cancellation', None),
    ('Your flight 6E 204 is cancelled due to operational reasons', 'flight-cancellation', None),
    ('I missed my connection in Delhi', 'missed-connection', None),
    ('missed the connecting flight at DEL', 'missed-connection', None),
    ('the hotel cancelled our booking', 'hotel-cancellation', None),
    ('Grand Dragon says our reservation is cancelled', 'hotel-cancellation', None),
    ('hotel has no room for us, overbooked', 'hotel-conflict', None),
    ('check-in is not possible, hotel is full', 'hotel-conflict', None),
    ('airport taxi never showed up', 'transfer-failure', None),
    ('our transfer driver did not arrive', 'transfer-failure', None),
    ('the cab broke down on the way to the airport', 'transfer-failure', None),
    ('Pangong tour cancelled because of the road', 'activity-cancellation', None),
    ('the safari has been called off', 'activity-cancellation', None),
    ('Nubra excursion is delayed by 2 hours', 'activity-delay', 120),
    ('tour starting 90 minutes late', 'activity-delay', 90),
    ('Delhi airport is closed', 'airport-closure', None),
    ('airport shut down, no flights are leaving', 'airport-closure', None),
    ('heavy snowfall, roads blocked, everything is stuck', 'weather-disruption', None),
    ('storm warning for tomorrow, flights may be affected', 'weather-disruption', None),
    ('cyclone approaching the coast', 'weather-disruption', None),
    ('flight delayed by an hour and a half', 'flight-delay', 90),
    ('flight is 1 hr 35 min late', 'flight-delay', 95),
    ('departure moved from 10:15 to 11:50', 'flight-delay', 95),
    ('hello how are you', None, None),
]

# 50 phrases already used to fix rules (see above)
SPENT = [
    ('IndiGo says my 6E-512 will leave 2 hours behind schedule', 'flight-delay', 120),
    ('boarding for Delhi pushed back by 40 minutes', 'flight-delay', 40),
    ('Air India AI 101 now departs 14:20 instead of 12:05', 'flight-delay', 135),
    ('They told us the Leh flight is running 3 hrs behind', 'flight-delay', 180),
    ('Our Goa flight was scrapped, no explanation', 'flight-cancellation', None),
    ('SpiceJet axed the Mumbai flight tonight', 'flight-cancellation', None),
    ('flight AI-202 is cancelled', 'flight-cancellation', None),
    ('we landed late and could not make our next flight', 'missed-connection', None),
    ('missed my onward flight because the first one was late', 'missed-connection', None),
    ('Hotel emailed to say they have cancelled the reservation', 'hotel-cancellation', None),
    ('the resort cancelled my stay for tomorrow night', 'hotel-cancellation', None),
    ('they say there are no rooms available at the Grand Dragon tonight', 'hotel-conflict', None),
    ('the hotel double booked my room', 'hotel-conflict', None),
    ("pickup car didn't turn up at arrivals", 'transfer-failure', None),
    ('our chauffeur is a no-show', 'transfer-failure', None),
    ('shuttle to the lake is unavailable today', 'transfer-failure', None),
    ('rafting trip got cancelled by the operator', 'activity-cancellation', None),
    ('the sightseeing tour was cancelled', 'activity-cancellation', None),
    ('trek start pushed by 3 hours', 'activity-delay', 180),
    ('the monastery visit is running an hour late', 'activity-delay', 60),
    ('Leh airport is shut today', 'airport-closure', None),
    ('airport closure announced for Delhi', 'airport-closure', None),
    ('flash floods near Leh, roads washed out', 'weather-disruption', None),
    ('severe fog expected tomorrow morning', 'weather-disruption', None),
    ('blizzard warning in Ladakh', 'weather-disruption', None),
    ('thanks, see you at the airport tomorrow', None, None),
    ('what time does breakfast start', None, None),
    ('my flight is on time', None, None),
    ('great hotel, loved the view', None, None),
    ('can you recommend a good restaurant in Leh', None, None),
    ('Our IndiGo flight to Goa is running about 50 minutes behind', 'flight-delay', 50),
    ('boarding is delayed by 1.5 hours', 'flight-delay', 90),
    ('6E 6571 is delayed, new time 15:40 instead of 13:55', 'flight-delay', 105),
    ('Our flight is delayed', 'flight-delay', None),
    ('Air India pulled the Leh flight this evening', 'flight-cancellation', None),
    ("they've scrubbed our flight to Chennai", 'flight-cancellation', None),
    ("Landed late so we won't make the Delhi connection", 'missed-connection', None),
    ("We're going to miss our onward flight at Mumbai", 'missed-connection', None),
    ('The hotel in Jaipur says our reservation was cancelled', 'hotel-cancellation', None),
    ("They can't honour our booking, the property is full tonight", 'hotel-conflict', None),
    ('Rooms are not available at the resort, they overbooked', 'hotel-conflict', None),
    ('The cab we booked from the airport never turned up', 'transfer-failure', None),
    ('Driver cancelled on us at the last minute', 'transfer-failure', None),
    ('The backwaters cruise was cancelled', 'activity-cancellation', None),
    ('Elephant ride is delayed by 45 minutes', 'activity-delay', 45),
    ('Kochi airport is closed because of the storm', 'airport-closure', None),
    ('Cyclone warning for the Goa coast', 'weather-disruption', None),
    ('Flight is on time, thanks', None, None),
    ('Is the pool open after 10pm?', None, None),
    ('We loved the Pangong trip', None, None),
]

# clean: measured once, no rule changed after
HELDOUT = [
    ('IndiGo 6E-203 will now depart at 18:45, was 16:30', 'flight-delay', 135),
    ('flight delayed by 2 hrs 15 mins due to fog', 'flight-delay', 135),
    ('my flight is delayed', 'flight-delay', None),
    ('just got an SMS that the Kolkata flight is cancelled', 'flight-cancellation', None),
    ('Vistara has cancelled UK 811', 'flight-cancellation', None),
    ('we missed our connecting flight in Bengaluru', 'missed-connection', None),
    ('the layover was too short and we missed the connection', 'missed-connection', None),
    ('booking at the Udaipur palace hotel got cancelled by the property', 'hotel-cancellation', None),
    ('the hotel gave away our room and has no vacancy', 'hotel-conflict', None),
    ('Our airport pickup is a no-show, been waiting 40 minutes', 'transfer-failure', None),
    ('the shuttle bus to the monastery broke down', 'transfer-failure', None),
    ('Snorkelling trip cancelled because of rough seas', 'activity-cancellation', None),
    ('the guided heritage walk starts 30 minutes late', 'activity-delay', 30),
    ('Jaipur airport closed until further notice', 'airport-closure', None),
    ('severe flooding in Kerala, trains and flights suspended', 'weather-disruption', None),
    ('landslide has blocked the Manali highway', 'weather-disruption', None),
    ("what's the weather like in Leh next week?", None, None),
    ('any good restaurants near the hotel?', None, None),
    ('thanks for sorting the cab, it arrived on time', None, None),
    ('check-in at the hotel was smooth', None, None),
]
