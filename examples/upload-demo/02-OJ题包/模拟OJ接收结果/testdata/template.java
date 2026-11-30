import java.io.*;
import java.util.*;
import java.util.regex.*;
public class Main {
    static int[] numbers(String text) {
        Matcher m = Pattern.compile("[0-9]+").matcher(text); List<Integer> values = new ArrayList<>(); while (m.find()) values.add(Integer.parseInt(m.group())); return values.stream().mapToInt(Integer::intValue).toArray();
    }
    public static void main(String[] args) throws Exception {
        String s=new BufferedReader(new InputStreamReader(System.in)).readLine();
        Solution solution=new Solution();
        int first = s.indexOf('"'), last = s.lastIndexOf('"');
        System.out.println(solution.longestStable(s.substring(first+1,last), Integer.parseInt(s.substring(s.indexOf(',',last)+1).trim())));
    }
}
