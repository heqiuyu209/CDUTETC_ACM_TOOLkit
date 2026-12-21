import java.nio.file.*;
import java.nio.charset.StandardCharsets;
import org.icpc.tools.contest.model.feed.ContestSource;
import org.icpc.tools.contest.model.resolver.ResolverLogic;

class Verify {
    public static void main(String[] args) throws Exception {
        var source = ContestSource.parseSource(Path.of("show.ndjson").toAbsolutePath().toString(), null, null);
        var contest = source.loadContest(null);
        source.waitForContestLoad();
        var errors = contest.validate();
        if (errors != null && !errors.isEmpty()) {
            System.exit(3);
        }
        var awards = new StringBuilder();
        for (var award : contest.getAwards()) {
            awards.append(award.getId()).append('\t').append(String.join(",", award.getTeamIds())).append('\n');
        }
        Files.writeString(Path.of("awards.tsv"), awards, StandardCharsets.UTF_8);
        var rows = new StringBuilder();
        for (var team : contest.getTeams()) {
            var s = contest.getStanding(team);
            rows.append(team.getId()).append('\t').append(s.getNumSolved()).append('\t')
                .append(s.getTime()).append('\t').append(s.getRank()).append('\n');
        }
        var steps = new ResolverLogic(contest, false).resolveFrom(false);
        Files.writeString(Path.of("engine.tsv"), steps.size() + "\t" + contest.getAwards().length + "\n" + rows, StandardCharsets.UTF_8);
        System.exit(0);
    }
}
